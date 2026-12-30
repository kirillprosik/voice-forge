"""PySide6 desktop shell for editing and assembling narration projects."""

from __future__ import annotations

import sys
from pathlib import Path
from uuid import UUID

try:
    from PySide6.QtCore import QSignalBlocker, Qt, QUrl
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtWidgets import (
        QApplication,
        QComboBox,
        QFileDialog,
        QHBoxLayout,
        QInputDialog,
        QLabel,
        QListWidget,
        QListWidgetItem,
        QMainWindow,
        QMessageBox,
        QPushButton,
        QSplitter,
        QTextEdit,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover - depends on optional desktop extra
    raise RuntimeError(
        "The Voice Forge desktop interface requires PySide6. "
        "Install it with: pip install -e '.[desktop]'"
    ) from exc

from voice_forge.assembly import AudioAssemblyError, AudioAssemblyService
from voice_forge.domain import Project, SegmentStatus, utc_now
from voice_forge.script import ScriptImportService
from voice_forge.storage import JsonProjectStore, ProjectStorageError


class VoiceForgeWindow(QMainWindow):
    """Project editor with segment preview and WAV master export."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Voice Forge")
        self.resize(1120, 760)

        self._store = JsonProjectStore()
        self._assembly = AudioAssemblyService()
        self._project: Project | None = None
        self._project_path: Path | None = None
        self._dirty = False
        self._loading = False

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

        editor_layout.addWidget(QLabel("Версия озвучки"))
        self.audio_versions = QComboBox()
        editor_layout.addWidget(self.audio_versions)

        playback = QHBoxLayout()
        self.play_button = QPushButton("Прослушать фрагмент")
        self.stop_button = QPushButton("Стоп")
        playback.addWidget(self.play_button)
        playback.addWidget(self.stop_button)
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

    def _update_actions(self) -> None:
        has_project = self._project is not None
        has_segment = has_project and self.segment_list.currentItem() is not None
        self.save_button.setEnabled(has_project)
        self.export_button.setEnabled(has_project and bool(self._project.segments))
        self.play_button.setEnabled(bool(has_segment and self._selected_audio()))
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
        if self.segment_list.count():
            self.segment_list.setCurrentRow(0)
        else:
            self._load_selected_segment(None, None)

    def _segment_label(self, segment) -> str:
        status = "озвучен" if segment.selected_audio else (
            "ошибка" if segment.status is SegmentStatus.FAILED else "без озвучки"
        )
        preview = " ".join(segment.text.split())
        if len(preview) > 58:
            preview = preview[:55] + "…"
        return f"{segment.order + 1:03d} · {status}\n{preview}"

    def _selected_segment(self):
        if self._project is None:
            return None
        item = self.segment_list.currentItem()
        if item is None:
            return None
        segment_id = UUID(item.data(Qt.ItemDataRole.UserRole))
        if segment_id is None:
            return None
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
            "Открыть проект Voice Forge",
            "",
            "Voice Forge project (*.vfproj)",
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
                "Voice Forge project (*.vfproj)",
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
        if self._confirm_discard():
            self._player.stop()
            event.accept()
        else:
            event.ignore()


def main() -> int:
    application = QApplication(sys.argv)
    application.setApplicationName("Voice Forge")
    window = VoiceForgeWindow()
    window.show()
    return application.exec()


if __name__ == "__main__":  # pragma: no cover - desktop entry point
    raise SystemExit(main())
