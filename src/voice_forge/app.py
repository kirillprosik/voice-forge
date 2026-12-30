"""PySide6 desktop application for Голосовой цех."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from threading import Event
from uuid import UUID, uuid4

try:
    from PySide6.QtCore import QSignalBlocker, QThread, Qt, QUrl, Signal
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtWidgets import (
        QApplication,
        QComboBox,
        QCheckBox,
        QDialog,
        QDialogButtonBox,
        QFormLayout,
        QProgressDialog,
        QFileDialog,
        QHBoxLayout,
        QInputDialog,
        QLabel,
        QListWidget,
        QListWidgetItem,
        QMainWindow,
        QMessageBox,
        QPushButton,
        QSpinBox,
        QSplitter,
        QTextEdit,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover - depends on optional desktop extra
    raise RuntimeError(
        "The Голосовой цех desktop interface requires PySide6. "
        "Install it with: pip install -e '.[desktop]'"
    ) from exc

from voice_forge.assembly import AudioAssemblyError, AudioAssemblyService
from voice_forge.batch_generation import BatchGenerationResult, BatchGenerationService
from voice_forge.domain import Project, SegmentStatus, VoiceProfile, utc_now
from voice_forge.generation import SegmentGenerationService
from voice_forge.moss_engine import MossTTSNanoEngine
from voice_forge.preview import VoicePreviewService
from voice_forge.reference_audio import ReferenceAudioError, inspect_reference_audio
from voice_forge.script import ScriptImportService
from voice_forge.storage import JsonProjectStore, ProjectStorageError
from voice_forge.variants import VoiceVariantComparisonService


class GenerationWorker(QThread):
    """Run slow model startup and synthesis without freezing the desktop UI."""

    completed_asset = Signal(object)
    failed_message = Signal(str)

    def __init__(self, service: SegmentGenerationService, project, segment, voice) -> None:
        super().__init__()
        self._service = service
        self._project = project
        self._segment = segment
        self._voice = voice

    def run(self) -> None:
        try:
            asset = self._service.generate(self._project, self._segment, self._voice)
        except Exception as exc:
            self.failed_message.emit(str(exc))
        else:
            self.completed_asset.emit(asset)


class VoicePreviewWorker(QThread):
    """Generate a short voice sample without adding it to a script segment."""

    completed_path = Signal(str)
    failed_message = Signal(str)

    def __init__(self, service: VoicePreviewService, voice, language: str, text: str) -> None:
        super().__init__()
        self._service = service
        self._voice = voice
        self._language = language
        self._text = text

    def run(self) -> None:
        try:
            result = self._service.generate(self._voice, self._language, self._text)
        except Exception as exc:
            self.failed_message.emit(str(exc))
        else:
            self.completed_path.emit(str(result.output_path))


class VoiceVariantWorker(QThread):
    """Generate a small set of samples with different seeds."""

    completed_variants = Signal(object)
    failed_message = Signal(str)

    def __init__(
        self,
        service: VoiceVariantComparisonService,
        voice: VoiceProfile,
        language: str,
        text: str,
        seeds: list[int],
    ) -> None:
        super().__init__()
        self._service = service
        self._voice = voice
        self._language = language
        self._text = text
        self._seeds = seeds

    def run(self) -> None:
        try:
            variants = self._service.generate(
                self._voice, self._language, self._text, self._seeds
            )
        except Exception as exc:
            self.failed_message.emit(str(exc))
        else:
            self.completed_variants.emit(variants)


class BatchGenerationWorker(QThread):
    """Run the pending-segment queue without blocking the desktop UI."""

    progress = Signal(int, int, str)
    completed_result = Signal(object)
    failed_message = Signal(str)

    def __init__(
        self,
        service: BatchGenerationService,
        project,
        voice,
        store: JsonProjectStore,
        project_path: Path,
    ) -> None:
        super().__init__()
        self._service = service
        self._project = project
        self._voice = voice
        self._store = store
        self._project_path = project_path
        self._cancel_event = Event()
        self.checkpoint_error: str | None = None

    def cancel(self) -> None:
        """Request cancellation after the current synthesis request."""
        self._cancel_event.set()

    def _on_progress(self, done: int, total: int, segment) -> None:
        try:
            self._store.save(self._project, self._project_path)
        except Exception as exc:
            self.checkpoint_error = str(exc)
        self.progress.emit(done, total, segment.text)

    def run(self) -> None:
        try:
            result = self._service.generate_pending(
                self._project,
                self._voice,
                on_progress=self._on_progress,
                should_cancel=self._cancel_event.is_set,
            )
        except Exception as exc:
            self.failed_message.emit(str(exc))
        else:
            self.completed_result.emit(result)


class VoiceForgeWindow(QMainWindow):
    """Project editor with segment preview and WAV master export."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Голосовой цех")
        self.resize(1120, 760)

        self._store = JsonProjectStore()
        self._assembly = AudioAssemblyService()
        self._project: Project | None = None
        self._project_path: Path | None = None
        self._dirty = False
        self._loading = False
        self._engine: MossTTSNanoEngine | None = None
        self._worker: QThread | None = None
        self._batch_progress: QProgressDialog | None = None
        self._last_generation_succeeded = False

        self._player = QMediaPlayer(self)
        self._audio_output = QAudioOutput(self)
        self._audio_output.setVolume(1.0)
        self._player.setAudioOutput(self._audio_output)
        self._player.errorOccurred.connect(self._on_player_error)
        self._player.playbackStateChanged.connect(self._update_actions)

        self._build_ui()
        self._update_actions()

    def _build_ui(self) -> None:
        root = QWidget(self)
        layout = QVBoxLayout(root)

        toolbar = QHBoxLayout()
        self.import_button = QPushButton("Импорт сценария")
        self.open_button = QPushButton("Открыть проект")
        self.save_button = QPushButton("Сохранить")
        self.export_button = QPushButton("Собрать WAV")
        for button in (
            self.import_button,
            self.open_button,
            self.save_button,
            self.export_button,
        ):
            toolbar.addWidget(button)
        toolbar.addStretch(1)
        layout.addLayout(toolbar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.segment_list = QListWidget()
        self.segment_list.setMinimumWidth(280)
        splitter.addWidget(self.segment_list)

        editor_panel = QWidget()
        editor_layout = QVBoxLayout(editor_panel)
        self.project_label = QLabel("Сценарий не открыт")
        self.project_label.setStyleSheet("font-weight: 600; font-size: 16px;")
        editor_layout.addWidget(self.project_label)

        editor_layout.addWidget(QLabel("Текст выбранного фрагмента"))
        self.text_editor = QTextEdit()
        self.text_editor.setPlaceholderText("Выбери фрагмент слева или импортируй сценарий…")
        editor_layout.addWidget(self.text_editor, 1)

        voice_row = QHBoxLayout()
        voice_row.addWidget(QLabel("Голосовой профиль"))
        self.voice_profiles = QComboBox()
        self.add_voice_button = QPushButton("Добавить голос")
        self.voice_settings_button = QPushButton("Параметры голоса")
        self.preview_voice_button = QPushButton("Проверить голос")
        self.compare_voice_button = QPushButton("Сравнить варианты")
        voice_row.addWidget(self.voice_profiles, 1)
        voice_row.addWidget(self.add_voice_button)
        voice_row.addWidget(self.voice_settings_button)
        voice_row.addWidget(self.preview_voice_button)
        voice_row.addWidget(self.compare_voice_button)
        editor_layout.addLayout(voice_row)

        editor_layout.addWidget(QLabel("Версия озвучки"))
        self.audio_versions = QComboBox()
        editor_layout.addWidget(self.audio_versions)

        playback = QHBoxLayout()
        self.play_button = QPushButton("Прослушать фрагмент")
        self.stop_button = QPushButton("Стоп")
        self.generate_button = QPushButton("Озвучить фрагмент")
        self.generate_all_button = QPushButton("Озвучить все")
        playback.addWidget(self.play_button)
        playback.addWidget(self.stop_button)
        playback.addWidget(self.generate_button)
        playback.addWidget(self.generate_all_button)
        playback.addStretch(1)
        editor_layout.addLayout(playback)
        splitter.addWidget(editor_panel)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter, 1)

        self.setCentralWidget(root)
        self.statusBar().showMessage("Готово к работе")

        self.import_button.clicked.connect(self._import_script)
        self.open_button.clicked.connect(self._open_project)
        self.save_button.clicked.connect(self._save_project)
        self.export_button.clicked.connect(self._export_master)
        self.segment_list.currentItemChanged.connect(self._load_selected_segment)
        self.text_editor.textChanged.connect(self._on_text_edited)
        self.audio_versions.currentIndexChanged.connect(self._on_audio_version_changed)
        self.play_button.clicked.connect(self._play_selected)
        self.stop_button.clicked.connect(self._player.stop)
        self.add_voice_button.clicked.connect(self._add_voice_profile)
        self.voice_settings_button.clicked.connect(self._edit_voice_settings)
        self.preview_voice_button.clicked.connect(self._preview_voice)
        self.compare_voice_button.clicked.connect(self._compare_voice_variants)
        self.voice_profiles.currentIndexChanged.connect(self._update_actions)
        self.generate_button.clicked.connect(self._generate_selected_segment)
        self.generate_all_button.clicked.connect(self._generate_pending_segments)

    def _update_actions(self) -> None:
        has_project = self._project is not None
        has_segment = has_project and self.segment_list.currentItem() is not None
        busy = self._worker is not None
        self.save_button.setEnabled(has_project and not busy)
        self.import_button.setEnabled(not busy)
        self.open_button.setEnabled(not busy)
        self.export_button.setEnabled(has_project and bool(self._project.segments) and not busy)
        self.add_voice_button.setEnabled(has_project and not busy)
        self.voice_settings_button.setEnabled(
            bool(has_project and self._selected_voice() and not busy)
        )
        self.preview_voice_button.setEnabled(
            bool(has_project and self._selected_voice() and not busy)
        )
        self.compare_voice_button.setEnabled(
            bool(has_project and self._selected_voice() and not busy)
        )
        self.voice_profiles.setEnabled(has_project and not busy)
        self.segment_list.setEnabled(not busy)
        self.text_editor.setEnabled(not busy)
        self.audio_versions.setEnabled(not busy)
        self.generate_button.setEnabled(
            bool(has_segment and self._selected_voice() and not busy)
        )
        self.generate_all_button.setEnabled(
            bool(has_project and self._selected_voice() and not busy)
        )
        self.play_button.setEnabled(bool(has_segment and self._selected_audio() and not busy))
        self.stop_button.setEnabled(
            self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        )

    def _confirm_discard(self) -> bool:
        if not self._dirty:
            return True
        answer = QMessageBox.question(
            self,
            "Несохранённые изменения",
            "В проекте есть несохранённые изменения. Продолжить без сохранения?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _set_project(self, project: Project, path: Path | None = None) -> None:
        self._player.stop()
        self._project = project
        self._project_path = path
        self._dirty = False
        self._refresh_segments()
        self.project_label.setText(project.title)
        self._refresh_voice_profiles()
        self.statusBar().showMessage(
            f"Открыт проект: {path}" if path else "Создан новый проект"
        )
        self._update_actions()

    def _refresh_segments(self) -> None:
        self._loading = True
        self.segment_list.clear()
        if self._project is not None:
            for segment in self._project.segments:
                item = QListWidgetItem(self._segment_label(segment))
                item.setData(Qt.ItemDataRole.UserRole, str(segment.id))
                self.segment_list.addItem(item)
        self._loading = False
        self._refresh_voice_profiles()
        if self.segment_list.count():
            self.segment_list.setCurrentRow(0)
        else:
            self._load_selected_segment(None, None)

    def _segment_label(self, segment) -> str:
        if segment.status is SegmentStatus.FAILED:
            status = "ошибка генерации" if segment.selected_audio else "ошибка"
        elif segment.selected_audio:
            status = "озвучен"
        else:
            status = "без озвучки"
        preview = " ".join(segment.text.split())
        if len(preview) > 58:
            preview = preview[:55] + "…"
        return f"{segment.order + 1:03d} · {status}\n{preview}"

    def _refresh_voice_profiles(self) -> None:
        self._loading = True
        blocker = QSignalBlocker(self.voice_profiles)
        self.voice_profiles.clear()
        if self._project is not None:
            for voice in self._project.voice_profiles:
                reference = "есть референс" if voice.reference_audio else "нет референса"
                self.voice_profiles.addItem(
                    f"{voice.name} · {voice.language} · {reference}",
                    str(voice.id),
                )
        del blocker
        self._loading = False
        self._update_actions()

    def _selected_voice(self):
        if self._project is None:
            return None
        voice_id = self.voice_profiles.currentData()
        if not voice_id:
            return None
        return next(
            (voice for voice in self._project.voice_profiles if str(voice.id) == voice_id),
            None,
        )

    def _edit_voice_settings(self) -> None:
        voice = self._selected_voice()
        if voice is None:
            return

        settings = dict(voice.generation_options)
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Параметры голоса · {voice.name}")
        form = QFormLayout(dialog)

        seed = QSpinBox(dialog)
        seed.setRange(0, 2_147_483_647)
        seed.setValue(int(settings.get("seed", 0)))
        seed.setToolTip(
            "Число инициализации генерации. Сохраняй значение для повторяемости "
            "эксперимента; меняй его для нового варианта."
        )
        form.addRow("Seed:", seed)

        token_limit = QSpinBox(dialog)
        token_limit.setRange(1, 512)
        token_limit.setValue(int(settings.get("voice_clone_max_text_tokens", 75)))
        token_limit.setToolTip(
            "Внутренний лимит текстовых токенов MOSS для клонирования голоса."
        )
        form.addRow("Лимит токенов:", token_limit)

        frame_limit = QSpinBox(dialog)
        frame_limit.setRange(1, 4096)
        frame_limit.setValue(int(settings.get("max_new_frames", 375)))
        frame_limit.setToolTip(
            "Ограничение длины генерации MOSS. Слишком низкое значение может "
            "обрезать аудио; слишком высокое увеличивает время обработки."
        )
        form.addRow("Максимум кадров:", frame_limit)

        normalize = QCheckBox("Нормализовать числа и даты перед озвучкой", dialog)
        normalize.setChecked(bool(settings.get("normalize_text", True)))
        form.addRow(normalize)

        note = QLabel(
            "Эти параметры управляют генерацией, но не меняют тембр голоса. "
            "Разный тембр задаётся референсной записью. Скорость, высота тона "
            "и эмоции пока не регулируются отдельными ползунками."
        )
        note.setWordWrap(True)
        form.addRow(note)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel,
            parent=dialog,
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)

        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        voice.generation_options = {
            "seed": seed.value(),
            "voice_clone_max_text_tokens": token_limit.value(),
            "max_new_frames": frame_limit.value(),
            "normalize_text": normalize.isChecked(),
        }
        self._project.updated_at = utc_now()
        self._dirty = True
        self._save_project()
        if self._dirty:
            self.statusBar().showMessage(
                "Параметры применены в текущем сеансе, но проект не удалось сохранить."
            )
        else:
            self.statusBar().showMessage(
                f"Параметры синтеза сохранены для профиля «{voice.name}»."
            )

    def _preview_voice(self) -> None:
        if self._project is None:
            return
        voice = self._selected_voice()
        if voice is None:
            return
        if self._project_path is None or self._dirty:
            self._save_project()
            if self._project_path is None or self._dirty:
                return
        if voice.reference_audio is None or not voice.reference_audio.is_file():
            QMessageBox.warning(
                self,
                "Нет записи голоса",
                "Для выбранного профиля не найден референсный аудиофайл.",
            )
            return

        phrase, accepted = QInputDialog.getText(
            self,
            "Проверка голосового профиля",
            "Короткая фраза для прослушивания:",
            text="В истории человечества есть события, которые изменили всё.",
        )
        if not accepted or not phrase.strip():
            return
        if len(phrase) > 500:
            QMessageBox.warning(
                self,
                "Слишком длинная проба",
                "Для проверки голоса используй не более 500 символов. "
                "Длинные тексты лучше проверять отдельными фрагментами сценария.",
            )
            return

        preview_dir = self._project_path.parent / "voice_previews"
        if self._engine is None:
            self._engine = MossTTSNanoEngine(
                output_dir=self._project_path.parent / "moss_runtime"
            )
        service = VoicePreviewService(self._engine, preview_dir)
        self._worker = VoicePreviewWorker(
            service, voice, self._project.language, phrase.strip()
        )
        self._worker.completed_path.connect(self._on_voice_preview_completed)
        self._worker.failed_message.connect(self._on_voice_preview_failed)
        self._worker.finished.connect(self._on_voice_preview_thread_finished)
        self.statusBar().showMessage(
            "Генерирую короткую пробу голоса. Первый запуск модели может занять время…"
        )
        self._update_actions()
        self._worker.start()

    def _compare_voice_variants(self) -> None:
        if self._project is None:
            return
        voice = self._selected_voice()
        if voice is None:
            return
        if self._project_path is None or self._dirty:
            self._save_project()
            if self._project_path is None or self._dirty:
                return
        if voice.reference_audio is None or not voice.reference_audio.is_file():
            QMessageBox.warning(
                self,
                "Нет записи голоса",
                "Для выбранного профиля не найден референсный аудиофайл.",
            )
            return

        phrase, accepted = QInputDialog.getText(
            self,
            "Сравнение вариантов голоса",
            "Одна короткая фраза для всех вариантов:",
            text="История человечества полна загадок и неожиданных открытий.",
        )
        if not accepted or not phrase.strip():
            return
        if len(phrase) > 500:
            QMessageBox.warning(
                self,
                "Слишком длинная проба",
                "Для сравнения используй не более 500 символов.",
            )
            return

        base_seed = int(voice.generation_options.get("seed", 0))
        seeds = [
            base_seed,
            (base_seed + 1) % 2_147_483_648,
            (base_seed + 2) % 2_147_483_648,
        ]
        preview_dir = self._project_path.parent / "voice_previews"
        if self._engine is None:
            self._engine = MossTTSNanoEngine(
                output_dir=self._project_path.parent / "moss_runtime"
            )
        service = VoiceVariantComparisonService(self._engine, preview_dir)
        self._worker = VoiceVariantWorker(
            service, voice, self._project.language, phrase.strip(), seeds
        )
        self._worker.completed_variants.connect(self._on_voice_variants_completed)
        self._worker.failed_message.connect(self._on_voice_preview_failed)
        self._worker.finished.connect(self._on_voice_preview_thread_finished)
        self.statusBar().showMessage(
            "Генерирую три варианта с разными seed. Это займёт больше времени, чем одна проба…"
        )
        self._update_actions()
        self._worker.start()

    def _on_voice_variants_completed(self, variants) -> None:
        if not variants:
            QMessageBox.warning(self, "Нет вариантов", "MOSS не вернул аудиоварианты.")
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("Сравнение вариантов голоса")
        dialog.resize(520, 300)
        layout = QVBoxLayout(dialog)
        layout.addWidget(
            QLabel(
                "Все фрагменты созданы с одинаковым текстом и настройками. "
                "Отличается только seed. Выбери вариант на слух."
            )
        )
        items = QListWidget(dialog)
        for index, variant in enumerate(variants, start=1):
            item = QListWidgetItem(
                f"Вариант {index} · seed {variant.seed} · "
                f"{variant.result.duration_seconds:.1f} с"
            )
            item.setData(Qt.ItemDataRole.UserRole, variant.seed)
            item.setData(Qt.ItemDataRole.UserRole + 1, str(variant.result.output_path))
            items.addItem(item)
        items.setCurrentRow(0)
        layout.addWidget(items, 1)

        controls = QHBoxLayout()
        play = QPushButton("Прослушать")
        apply = QPushButton("Использовать seed")
        close = QPushButton("Закрыть")
        controls.addWidget(play)
        controls.addWidget(apply)
        controls.addWidget(close)
        layout.addLayout(controls)

        def play_selected() -> None:
            item = items.currentItem()
            if item is None:
                return
            path = Path(item.data(Qt.ItemDataRole.UserRole + 1))
            if not path.is_file():
                QMessageBox.warning(dialog, "Файл не найден", "Пробная запись не найдена.")
                return
            self._player.setSource(QUrl.fromLocalFile(str(path.resolve())))
            self._player.play()

        def apply_selected() -> None:
            item = items.currentItem()
            voice = self._selected_voice()
            if item is None or voice is None or self._project is None:
                return
            voice.generation_options = dict(voice.generation_options)
            voice.generation_options["seed"] = int(
                item.data(Qt.ItemDataRole.UserRole)
            )
            self._project.updated_at = utc_now()
            self._dirty = True
            self._save_project()
            if self._dirty:
                QMessageBox.warning(
                    dialog,
                    "Не удалось сохранить",
                    "Seed применён в текущем сеансе, но проект не удалось сохранить.",
                )
            else:
                self.statusBar().showMessage(
                    f"Для профиля «{voice.name}» сохранён seed "
                    f"{voice.generation_options['seed']}."
                )
            dialog.accept()

        play.clicked.connect(play_selected)
        apply.clicked.connect(apply_selected)
        close.clicked.connect(dialog.reject)
        items.itemDoubleClicked.connect(lambda _item: play_selected())
        dialog.exec()

    def _on_voice_preview_completed(self, path: str) -> None:
        preview_path = Path(path)
        if not preview_path.is_file():
            self.statusBar().showMessage("Пробный аудиофайл не найден.")
            return
        self._player.setSource(QUrl.fromLocalFile(str(preview_path.resolve())))
        self._player.play()
        self.statusBar().showMessage("Проба голоса готова и воспроизводится.")

    def _on_voice_preview_failed(self, message: str) -> None:
        QMessageBox.critical(
            self,
            "Не удалось проверить голос",
            f"{message}\n\nПроверь установку MOSS-TTS-Nano и запись голоса.",
        )

    def _on_voice_preview_thread_finished(self) -> None:
        self._worker = None
        self._update_actions()

    def _add_voice_profile(self) -> None:
        if self._project is None:
            return
        if self._project_path is None or self._dirty:
            self._save_project()
            if self._project_path is None or self._dirty:
                return
        name, accepted = QInputDialog.getText(
            self,
            "Новый голосовой профиль",
            "Название голоса:",
        )
        if not accepted or not name.strip():
            return
        reference, _ = QFileDialog.getOpenFileName(
            self,
            "Выбери запись голоса",
            "",
            "WAV PCM (*.wav)",
        )
        if not reference:
            return
        reference_path = Path(reference).resolve()
        if not reference_path.is_file():
            QMessageBox.warning(self, "Файл не найден", "Запись голоса не найдена.")
            return
        try:
            report = inspect_reference_audio(reference_path)
        except ReferenceAudioError as exc:
            QMessageBox.warning(
                self,
                "Не удалось проверить запись",
                f"{exc}\n\nВыбери несжатый WAV PCM-файл.",
            )
            return

        summary = (
            f"Длительность: {report.duration_seconds:.1f} с\n"
            f"Формат: WAV PCM, {report.sample_width_bytes * 8} бит\n"
            f"Частота: {report.sample_rate} Гц · каналов: {report.channels}\n"
            f"Пиковый уровень: {report.peak_dbfs:.1f} dBFS\n"
            f"Средний уровень: {report.rms_dbfs:.1f} dBFS"
        )
        if report.warnings:
            summary += "\n\nЗамечания:\n• " + "\n• ".join(report.warnings)
            summary += "\n\nПродолжить с этой записью?"
            answer = QMessageBox.warning(
                self,
                "Проверь качество референса",
                summary,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
        else:
            answer = QMessageBox.question(
                self,
                "Референс проверен",
                summary + "\n\nЗапись выглядит пригодной для первичной пробы. Продолжить?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
        if answer != QMessageBox.StandardButton.Yes:
            return

        consent = QMessageBox.question(
            self,
            "Подтверждение прав на голос",
            "Подтверди, что это твой голос или у тебя есть разрешение "
            "на его использование и клонирование.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if consent != QMessageBox.StandardButton.Yes:
            return
        reference_dir = self._project_path.parent / "voice_references"
        stored_reference = reference_dir / f"{uuid4().hex}_{reference_path.name}"
        try:
            reference_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(reference_path, stored_reference)
        except OSError as exc:
            QMessageBox.critical(
                self,
                "Не удалось скопировать запись",
                f"Не удалось сохранить референс рядом с проектом: {exc}",
            )
            return
        voice = VoiceProfile(
            name=name.strip(),
            language=self._project.language,
            reference_audio=stored_reference.resolve(),
        )
        self._project.voice_profiles.append(voice)
        self._project.updated_at = utc_now()
        self._dirty = True
        self._refresh_voice_profiles()
        self.voice_profiles.setCurrentIndex(self.voice_profiles.count() - 1)
        self.statusBar().showMessage(
            "Голосовой профиль добавлен. Сохрани проект, чтобы не потерять его."
        )

    def _generate_selected_segment(self) -> None:
        if self._project is None:
            return
        if self._project_path is None:
            QMessageBox.information(
                self,
                "Сначала сохрани проект",
                "Перед генерацией сохрани проект. Аудиофайлы будут храниться рядом "
                "с ним, чтобы проект можно было переносить вместе с папкой.",
            )
            self._save_project()
            if self._project_path is None:
                return
        if self._dirty:
            self._save_project()
            if self._dirty:
                return
        segment = self._selected_segment()
        voice = self._selected_voice()
        if segment is None or voice is None:
            QMessageBox.information(
                self,
                "Не выбран фрагмент или голос",
                "Выбери фрагмент и голосовой профиль.",
            )
            return
        if voice.reference_audio is None or not voice.reference_audio.is_file():
            QMessageBox.warning(
                self,
                "Нет записи голоса",
                "Для этого профиля не найден референсный аудиофайл.",
            )
            return
        if not segment.text.strip():
            QMessageBox.warning(self, "Пустой фрагмент", "Добавь текст перед озвучкой.")
            return

        if self._engine is None:
            runtime_dir = self._project_path.parent / "moss_runtime"
            self._engine = MossTTSNanoEngine(output_dir=runtime_dir)
        output_dir = self._project_path.parent / "audio"
        service = SegmentGenerationService(self._engine, output_dir)
        self._last_generation_succeeded = False
        self._worker = GenerationWorker(service, self._project, segment, voice)
        self._worker.completed_asset.connect(self._on_generation_completed)
        self._worker.failed_message.connect(self._on_generation_failed)
        self._worker.finished.connect(self._on_generation_thread_finished)
        self.statusBar().showMessage(
            "Запускаю MOSS и озвучиваю фрагмент. Первый запуск может занять несколько минут…"
        )
        self._update_actions()
        self._worker.start()

    def _on_generation_completed(self, asset) -> None:
        self._last_generation_succeeded = True
        self._dirty = True
        self._refresh_current_item()
        self._load_selected_segment()
        self._save_project()
        if not self._dirty:
            self.statusBar().showMessage(
                f"Фрагмент озвучен и проект сохранён · {asset.duration_seconds:.1f} сек."
            )
        else:
            self.statusBar().showMessage(
                "Фрагмент озвучен, но проект не удалось сохранить. Нажми «Сохранить»."
            )

    def _on_generation_failed(self, message: str) -> None:
        self._dirty = True
        self._refresh_current_item()
        self.statusBar().showMessage("Не удалось озвучить фрагмент.")
        self._save_project()
        QMessageBox.critical(
            self,
            "Ошибка генерации",
            f"{message}\n\nПроверь установку MOSS-TTS-Nano и запись голоса.",
        )

    def _on_generation_thread_finished(self) -> None:
        self._worker = None
        self._update_actions()
        if self._dirty and self._last_generation_succeeded:
            self.statusBar().showMessage(
                "Генерация завершена. Сохрани проект, чтобы сохранить новую версию."
            )
        elif self._dirty:
            self.statusBar().showMessage(
                "Не удалось сохранить статус ошибки. Нажми «Сохранить», чтобы не потерять его."
            )

    def _generate_pending_segments(self) -> None:
        if self._project is None:
            return
        if self._project_path is None:
            QMessageBox.information(
                self,
                "Сначала сохрани проект",
                "Перед пакетной озвучкой сохрани проект. Все аудиофайлы будут "
                "располагаться рядом с ним.",
            )
            self._save_project()
            if self._project_path is None:
                return
        if self._dirty:
            self._save_project()
            if self._dirty:
                return

        voice = self._selected_voice()
        if voice is None:
            QMessageBox.information(
                self,
                "Не выбран голос",
                "Выбери голосовой профиль перед запуском очереди.",
            )
            return
        if voice.reference_audio is None or not voice.reference_audio.is_file():
            QMessageBox.warning(
                self,
                "Нет записи голоса",
                "Для выбранного профиля не найден референсный аудиофайл.",
            )
            return

        pending_count = sum(
            segment.status
            in {
                SegmentStatus.DRAFT,
                SegmentStatus.READY,
                SegmentStatus.FAILED,
            }
            for segment in self._project.segments
        )
        if pending_count == 0:
            QMessageBox.information(
                self,
                "Нет фрагментов для озвучки",
                "Все фрагменты уже имеют готовую озвучку.",
            )
            return

        if self._engine is None:
            runtime_dir = self._project_path.parent / "moss_runtime"
            self._engine = MossTTSNanoEngine(output_dir=runtime_dir)
        generation = SegmentGenerationService(
            self._engine,
            self._project_path.parent / "audio",
        )
        batch = BatchGenerationService(generation)
        self._worker = BatchGenerationWorker(
            batch, self._project, voice, self._store, self._project_path
        )
        self._worker.progress.connect(self._on_batch_progress)
        self._worker.completed_result.connect(self._on_batch_completed)
        self._worker.failed_message.connect(self._on_batch_failed)
        self._worker.finished.connect(self._on_batch_thread_finished)

        self._batch_progress = QProgressDialog(
            "Подготовка очереди…",
            "Остановить после текущего фрагмента",
            0,
            pending_count,
            self,
        )
        self._batch_progress.setWindowTitle("Пакетная озвучка")
        self._batch_progress.setWindowModality(Qt.WindowModality.WindowModal)
        self._batch_progress.setMinimumDuration(0)
        self._batch_progress.setAutoClose(False)
        self._batch_progress.setAutoReset(False)
        self._batch_progress.canceled.connect(self._worker.cancel)

        self.statusBar().showMessage(
            f"Пакетная озвучка: в очереди {pending_count} фрагментов…"
        )
        self._update_actions()
        self._worker.start()

    def _on_batch_progress(self, done: int, total: int, text: str) -> None:
        if self._batch_progress is None:
            return
        self._batch_progress.setMaximum(total)
        self._batch_progress.setValue(done)
        preview = " ".join(text.split())
        if len(preview) > 72:
            preview = preview[:69] + "…"
        self._batch_progress.setLabelText(
            f"Готово {done} из {total}.\nПоследний фрагмент: {preview}"
        )

    def _on_batch_completed(self, result: BatchGenerationResult) -> None:
        self._dirty = True
        self._refresh_segments()
        self._load_selected_segment()
        self._save_project()

        summary = (
            f"Успешно озвучено: {result.succeeded}\n"
            f"Ошибок: {len(result.failures)}\n"
            f"Пропущено готовых: {result.skipped}"
        )
        if result.cancelled:
            summary += "\nОчередь остановлена после текущего фрагмента."
        if self._dirty:
            summary += "\n\nПроект не удалось сохранить. Нажми «Сохранить»."
        else:
            summary += "\n\nПроект автоматически сохранён."
        if result.failures:
            details = "\n".join(
                f"• {failure.segment_id}: {failure.message}"
                for failure in result.failures[:5]
            )
            if len(result.failures) > 5:
                details += f"\n…и ещё {len(result.failures) - 5} ошибок."
            summary += f"\n\nПервые ошибки:\n{details}"
        self.statusBar().showMessage(
            f"Очередь завершена: {result.succeeded}/{result.total} успешно."
        )
        QMessageBox.information(self, "Пакетная озвучка завершена", summary)

    def _on_batch_failed(self, message: str) -> None:
        if self._project is not None:
            self._dirty = True
            self._refresh_segments()
            self._save_project()
        QMessageBox.critical(
            self,
            "Ошибка пакетной озвучки",
            f"Очередь аварийно остановлена: {message}",
        )

    def _on_batch_thread_finished(self) -> None:
        if self._batch_progress is not None:
            self._batch_progress.close()
            self._batch_progress = None
        self._worker = None
        self._update_actions()

    def _selected_segment(self):
        if self._project is None:
            return None
        item = self.segment_list.currentItem()
        if item is None:
            return None
        raw_segment_id = item.data(Qt.ItemDataRole.UserRole)
        if not raw_segment_id:
            return None
        segment_id = UUID(raw_segment_id)
        return next(
            (segment for segment in self._project.segments if segment.id == segment_id),
            None,
        )

    def _selected_audio(self):
        segment = self._selected_segment()
        return segment.selected_audio if segment else None

    def _load_selected_segment(self, *_args) -> None:
        segment = self._selected_segment()
        self._loading = True
        text_blocker = QSignalBlocker(self.text_editor)
        combo_blocker = QSignalBlocker(self.audio_versions)
        self.text_editor.setPlainText(segment.text if segment else "")
        self.audio_versions.clear()
        if segment is not None:
            self.audio_versions.addItem("Не выбрана", None)
            for index, asset in enumerate(segment.audio_versions, start=1):
                source_text = asset.generation_options.get("voice_forge_source_text")
                stale_label = " · старая редакция" if (
                    source_text is not None and source_text != segment.text
                ) else ""
                label = (
                    f"Версия {index} · {asset.duration_seconds:.1f} сек · "
                    f"{asset.sample_rate} Гц{stale_label}"
                )
                self.audio_versions.addItem(label, str(asset.id))
            selected_index = 0
            if segment.selected_audio_id is not None:
                for index in range(1, self.audio_versions.count()):
                    if self.audio_versions.itemData(index) == str(segment.selected_audio_id):
                        selected_index = index
                        break
            self.audio_versions.setCurrentIndex(selected_index)
        del text_blocker, combo_blocker
        self._loading = False
        self._update_actions()

    def _refresh_current_item(self) -> None:
        segment = self._selected_segment()
        item = self.segment_list.currentItem()
        if segment is not None and item is not None:
            item.setText(self._segment_label(segment))
        self._update_actions()

    def _on_text_edited(self) -> None:
        if self._loading:
            return
        segment = self._selected_segment()
        if segment is None:
            return
        updated_text = self.text_editor.toPlainText()
        if updated_text == segment.text:
            return
        segment.text = updated_text
        segment.source_start = None
        segment.source_end = None
        segment.selected_audio_id = None
        segment.status = SegmentStatus.DRAFT
        self._project.updated_at = utc_now()
        self._dirty = True
        self._loading = True
        blocker = QSignalBlocker(self.audio_versions)
        self.audio_versions.setCurrentIndex(0 if self.audio_versions.count() else -1)
        del blocker
        self._loading = False
        self._refresh_current_item()

    def _on_audio_version_changed(self, index: int) -> None:
        if self._loading:
            return
        segment = self._selected_segment()
        if segment is None:
            return
        asset_id = self.audio_versions.itemData(index) if index >= 0 else None
        if asset_id:
            candidate = next(
                (asset for asset in segment.audio_versions if str(asset.id) == asset_id),
                None,
            )
            if candidate is not None:
                source_text = candidate.generation_options.get("voice_forge_source_text")
                if source_text is not None and source_text != segment.text:
                    answer = QMessageBox.warning(
                        self,
                        "Старая редакция текста",
                        "Эта озвучка была создана для другой версии текста. "
                        "Она может не соответствовать текущему фрагменту. Использовать её?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No,
                    )
                    if answer != QMessageBox.StandardButton.Yes:
                        blocker = QSignalBlocker(self.audio_versions)
                        self.audio_versions.setCurrentIndex(0)
                        del blocker
                        asset_id = None
        segment.selected_audio_id = UUID(asset_id) if asset_id else None
        segment.status = SegmentStatus.GENERATED if asset_id else SegmentStatus.DRAFT
        self._project.updated_at = utc_now()
        self._dirty = True
        self._refresh_current_item()

    def _import_script(self) -> None:
        if not self._confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Импорт сценария",
            "",
            "Текстовые файлы (*.txt);;Все файлы (*)",
        )
        if not path:
            return
        source_path = Path(path)
        try:
            source_text = source_path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            QMessageBox.critical(self, "Ошибка импорта", str(exc))
            return
        title, accepted = QInputDialog.getText(
            self,
            "Название проекта",
            "Название выпуска:",
        )
        if not accepted:
            return
        try:
            project = ScriptImportService().create_project(
                title.strip() or source_path.stem,
                source_text,
            )
        except (ValueError, TypeError) as exc:
            QMessageBox.critical(self, "Не удалось создать проект", str(exc))
            return
        self._set_project(project)
        self._dirty = True
        self.statusBar().showMessage(
            f"Импортировано фрагментов: {len(project.segments)}. Сохрани проект."
        )

    def _open_project(self) -> None:
        if not self._confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Открыть проект Голосового цеха",
            "",
            "Проекты Голосового цеха (*.vfproj)",
        )
        if not path:
            return
        try:
            project = self._store.load(Path(path))
        except ProjectStorageError as exc:
            QMessageBox.critical(self, "Ошибка открытия проекта", str(exc))
            return
        self._set_project(project, Path(path).resolve())

    def _save_project(self) -> None:
        if self._project is None:
            return
        path = self._project_path
        if path is None:
            selected, _ = QFileDialog.getSaveFileName(
                self,
                "Сохранить проект",
                f"{self._project.title}.vfproj",
                "Проекты Голосового цеха (*.vfproj)",
            )
            if not selected:
                return
            path = Path(selected)
            if path.suffix.lower() != ".vfproj":
                path = path.with_suffix(".vfproj")
        try:
            self._store.save(self._project, path)
        except ProjectStorageError as exc:
            QMessageBox.critical(self, "Ошибка сохранения", str(exc))
            return
        self._project_path = path.resolve()
        self._dirty = False
        self.statusBar().showMessage(f"Проект сохранён: {self._project_path}")

    def _play_selected(self) -> None:
        asset = self._selected_audio()
        if asset is None:
            QMessageBox.information(
                self,
                "Нет выбранной озвучки",
                "Сначала выбери версию аудио для этого фрагмента.",
            )
            return
        if not asset.path.is_file():
            QMessageBox.warning(
                self,
                "Файл не найден",
                f"Не найден аудиофайл:\n{asset.path}",
            )
            return
        self._player.setSource(QUrl.fromLocalFile(str(asset.path.resolve())))
        self._player.play()
        self._update_actions()

    def _export_master(self) -> None:
        if self._project is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Экспорт итоговой дорожки",
            f"{self._project.title}.wav",
            "WAV audio (*.wav)",
        )
        if not path:
            return
        destination = Path(path)
        if destination.suffix.lower() != ".wav":
            destination = destination.with_suffix(".wav")
        pause, accepted = QInputDialog.getDouble(
            self,
            "Пауза между фрагментами",
            "Длительность паузы (секунд):",
            0.0,
            0.0,
            10.0,
            2,
        )
        if not accepted:
            return
        try:
            result = self._assembly.assemble(
                self._project,
                destination,
                pause_seconds=pause,
            )
        except (AudioAssemblyError, OSError, ValueError) as exc:
            QMessageBox.critical(self, "Ошибка экспорта", str(exc))
            return
        self.statusBar().showMessage(
            f"Экспортировано {result.segment_count} фрагментов · "
            f"{result.duration_seconds / 60:.1f} мин · {result.output_path}"
        )
        QMessageBox.information(
            self,
            "Экспорт завершён",
            f"Файл создан:\n{result.output_path}\n\n"
            f"Длительность: {result.duration_seconds / 60:.2f} мин\n"
            f"Формат: WAV PCM · {result.sample_rate} Гц · {result.channels} канал(а)",
        )

    def _on_player_error(self, _error, message: str) -> None:
        self.statusBar().showMessage(f"Ошибка воспроизведения: {message}")
        self._update_actions()

    def closeEvent(self, event) -> None:
        if self._worker is not None and self._worker.isRunning():
            QMessageBox.information(
                self,
                "Идёт генерация",
                "Дождись завершения озвучки, чтобы не оборвать запись.",
            )
            event.ignore()
            return
        if self._confirm_discard():
            self._player.stop()
            if self._engine is not None:
                self._engine.stop()
            event.accept()
        else:
            event.ignore()


def main() -> int:
    application = QApplication(sys.argv)
    application.setApplicationName("Голосовой цех")
    window = VoiceForgeWindow()
    window.show()
    return application.exec()


if __name__ == "__main__":  # pragma: no cover - desktop entry point
    raise SystemExit(main())
