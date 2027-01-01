"""Page that designs, copies and tries out narrators."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QLineEdit,
    QListWidgetItem,
    QMessageBox,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import narrators
from .jobs import Work
from .models import LANGUAGES
from .widgets import button, card, choice, form, note, results, row

if TYPE_CHECKING:
    from .library import Library

# OmniVoice understands these words. The labels are what the page shows.
STYLES = {
    "Voice": {"Man": "male", "Woman": "female"},
    "Age": {
        "Any": "",
        "Child": "child",
        "Teenager": "teenager",
        "Young adult": "young adult",
        "Middle-aged": "middle-aged",
        "Elderly": "elderly",
    },
    "Pitch": {
        "Any": "",
        "Very deep": "very low pitch",
        "Deep": "low pitch",
        "Medium": "moderate pitch",
        "High": "high pitch",
        "Very high": "very high pitch",
    },
}
PACES = {"Slow": 0.75, "Normal": 1.0, "Brisk": 1.15}
# Recordings for passages in other moods. The main one is for calm narration.
MOODS = {
    "Main recording": "",
    "Cheerful": "cheerful",
    "Sad": "sad",
    "Tense": "tense",
    "Angry": "angry",
    "Dialogue": "dialogue",
}


class NarratorsPage(QWidget):
    """Keep narrators for live reading and for audiobooks."""

    def __init__(self, library: Library) -> None:
        super().__init__()
        self.library = library
        self.player = None
        self.scratch: TemporaryDirectory[str] | None = None
        self.takes: list[Path] = []
        self.clip: Path | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 14, 0, 0)
        layout.setSpacing(14)
        layout.addWidget(
            note(
                "Your narrators appear in the reader under Live voice, for OmniVoice,"
                " Zonos3 Mini and Higgs TTS 3. They sound most natural in the language of their"
                " own recording."
            )
        )
        columns = row(layout)
        columns.setSpacing(16)
        layout.setStretch(1, 1)

        box, content = card("YOUR NARRATORS")
        columns.addWidget(box, 1)
        self.list = results()
        self.list.currentRowChanged.connect(self.selected)
        content.addWidget(self.list, 1)
        self.listen = button("Play", self.play_saved, "mode")
        self.delete = button("Remove", self.remove, "mode")
        row(content, self.listen, self.delete)
        self.engine = choice()
        self.engine.addItem("OmniVoice", "omni")
        self.engine.addItem("Zonos3 Mini", "zonos")
        self.engine.addItem("Higgs TTS 3", "higgs")
        self.engine.setAccessibleName("Speech model")
        self.hear = button("Hear it read", self.read, "mode")
        row(content, self.engine, self.hear).setStretch(0, 1)

        box, content = card("NEW NARRATOR")
        columns.addWidget(box, 1)
        self.design = button("Design", lambda: self.show_way(0), "mode")
        self.copy = button("Copy a recording", lambda: self.show_way(1), "mode")
        self.ways = QButtonGroup(self)
        for b in (self.design, self.copy):
            b.setCheckable(True)
            self.ways.addButton(b)
        row(content, self.design, self.copy)
        fields = form(content)
        self.lang = choice()
        for name, code in sorted((name, code) for code, (name, _) in LANGUAGES.items()):
            self.lang.addItem(name, code)
        self.lang.currentIndexChanged.connect(self.sample)
        fields.addWidget(note("Language"), 0, 0)
        fields.addWidget(self.lang, 0, 1)

        self.way = QStackedWidget()
        content.addWidget(self.way)
        designer, recording = QWidget(), QWidget()
        for page in (designer, recording):
            inner = QVBoxLayout(page)
            inner.setContentsMargins(0, 0, 0, 0)
            inner.setSpacing(10)
            self.way.addWidget(page)
        fields = form(designer.layout())
        self.style = {}
        for i, (name, options) in enumerate([*STYLES.items(), ("Pace", PACES)]):
            self.style[name] = combo = choice()
            combo.setMinimumContentsLength(6)
            for text, value in options.items():
                combo.addItem(text, value)
            fields.addWidget(note(name), i // 2, i % 2 * 2)
            fields.addWidget(combo, i // 2, i % 2 * 2 + 1)
        fields.setColumnStretch(3, 1)
        self.style["Pace"].setCurrentText("Normal")
        self.file = button("Choose a recording…", self.choose, "mode")
        recording.layout().addWidget(self.file)
        recording.layout().addWidget(
            note(
                "1 to 20 seconds of one clear voice, best 5 to 10. Use your own voice,"
                " or one whose owner has agreed."
            )
        )
        fields = form(recording.layout())
        self.mood = choice()
        for text, value in MOODS.items():
            self.mood.addItem(text, value)
        self.mood.currentIndexChanged.connect(self.refresh)
        fields.addWidget(note("Use for"), 0, 0)
        fields.addWidget(self.mood, 0, 1)
        fields.setColumnStretch(1, 1)
        recording.layout().addWidget(
            note(
                "To add a mood, enter the name of a narrator you have and record the"
                " same person again."
            )
        )
        recording.layout().addStretch(1)

        self.caption = note()
        content.addWidget(self.caption)
        self.text = QTextEdit()
        self.text.setAcceptRichText(False)
        self.text.setTabChangesFocus(True)
        self.text.setFixedHeight(92)
        content.addWidget(self.text)
        self.make = button("Design three takes", self.create)
        content.addWidget(self.make)
        self.group = QButtonGroup(self)
        self.plays = []
        for i in range(narrators.TAKES):
            b = button(f"▶ {i + 1}", lambda i=i: self.play(self.takes[i]), "mode")
            b.setCheckable(True)
            b.setAccessibleName(f"Take {i + 1}")
            self.group.addButton(b, i)
            self.plays.append(b)
        row(content, *self.plays)
        content.addStretch(1)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Name of the narrator")
        self.name.textChanged.connect(self.refresh)
        self.keep = button("Save", self.save)
        row(content, self.name, self.keep).setStretch(0, 1)
        self.group.buttonClicked.connect(self.refresh)
        self.typed = {0: "", 1: ""}
        self.design.setChecked(True)
        self.lang.setCurrentIndex(max(0, self.lang.findData(library.codes()[0])))
        self.show_way(0)
        self.reload()

    def show_way(self, way: int) -> None:
        """Switch between designing a voice and copying a recording."""
        self.typed[self.way.currentIndex()] = self.text.toPlainText()
        self.way.setCurrentIndex(way)
        self.text.setPlainText(self.typed[way])
        self.caption.setText(
            "The exact words of the recording"
            if way
            else "What the narrator says in the sample"
        )
        self.text.setPlaceholderText(
            "Write down what is said"
            if way
            else "One or two sentences in this language"
        )
        self.make.setVisible(not way)
        for b in self.plays:
            b.setVisible(not way)
        self.sample()
        self.refresh()

    def sample(self) -> None:
        """Offer a sample text in the language, unless the user wrote one."""
        written = self.text.toPlainText().strip()
        if self.way.currentIndex() == 0 and (
            not written or written in narrators.SAMPLES.values()
        ):
            self.text.setPlainText(narrators.SAMPLES.get(self.lang.currentData(), ""))

    def reload(self, name: str = "") -> None:
        """List the saved narrators and select one of them."""
        self.list.clear()
        self.clips = narrators.saved()
        for i, (title, clip) in enumerate(self.clips.items()):
            code = narrators.language(clip)
            spoken = LANGUAGES.get(code, ("Language unknown",))[0]
            moods = "".join(f" · {mood}" for mood in narrators.recordings(title))
            item = QListWidgetItem(f"{title}\n{spoken}{moods}")
            item.setData(256, title)
            self.list.addItem(item)
            if title == name or not i:
                self.list.setCurrentRow(i)
        self.selected()

    def selected(self) -> None:
        """Enable the buttons that need a narrator."""
        for b in (self.listen, self.delete, self.hear):
            b.setEnabled(self.list.currentRow() >= 0)

    def refresh(self) -> None:
        """Enable the buttons for what has been made so far."""
        for b in self.plays:
            b.setEnabled(bool(self.takes))
        ready = self.clip if self.way.currentIndex() else self.group.checkedId() >= 0
        name = narrators.clean(self.name.text())
        if self.way.currentIndex() and self.mood.currentData():
            ready = ready and name in narrators.saved()
        self.keep.setEnabled(bool(ready and name))

    def current(self) -> str:
        """Return the name of the selected narrator."""
        return self.list.currentItem().data(256)

    def folder(self) -> str:
        """Return a folder for recordings that are not saved yet."""
        if self.scratch is None:
            self.scratch = TemporaryDirectory(prefix="libris-")
        return self.scratch.name

    def play(self, path: Path) -> None:
        """Play a recording inside the window."""
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

        if self.player is None:
            self.player = QMediaPlayer(self)
            self.player.setAudioOutput(QAudioOutput(self))
        # A new take can have the name of the last one.
        self.player.setSource(QUrl())
        self.player.setSource(QUrl.fromLocalFile(str(path)))
        self.player.play()

    def silence(self) -> None:
        """Stop the recording that is playing and let go of its file."""
        if self.player:
            self.player.stop()
            self.player.setSource(QUrl())

    def ask(self, message: str, done: Any, **request: Any) -> None:
        """Run a request to the speech models as the library's task."""
        self.silence()
        program = self.library.audio.program.text().strip()
        request["out"] = self.folder()
        self.library.task(
            message, Work(narrators.ask, program, request, report=True), done
        )

    def create(self) -> None:
        """Design new takes."""
        text = self.text.toPlainText().strip()
        if not text:
            self.library.status.setText(
                "Write one or two sentences in this language first."
            )
            return
        words = [self.style[name].currentData() for name in STYLES]
        self.takes = []
        self.group.setExclusive(False)
        for b in self.plays:
            b.setChecked(False)
        self.group.setExclusive(True)
        self.refresh()
        # A take belongs to the words and language it was made with.
        self.made = text, self.lang.currentData()

        def done(paths: list[str]) -> None:
            self.takes = [Path(p) for p in paths]
            self.refresh()
            self.library.status.setText(
                "Play the takes and leave the best one selected. Then give it a name."
            )

        self.ask(
            "Starting OmniVoice…",
            done,
            action="design",
            style=", ".join(filter(None, words)),
            speed=self.style["Pace"].currentData(),
            text=text,
            lang=self.lang.currentData(),
        )

    def choose(self) -> None:
        """Pick a recording to copy and check it."""
        path = QFileDialog.getOpenFileName(
            self, "Choose a recording", "", "Recordings (*.wav *.flac *.mp3)"
        )[0]
        if not path:
            return

        def done(copied: str) -> None:
            self.clip = Path(copied)
            self.file.setText(Path(path).name)
            self.refresh()
            self.library.status.setText("Write down the words of the recording.")
            self.play(self.clip)

        self.clip = None
        self.file.setText("Choose a recording…")
        self.refresh()
        self.ask("Opening the recording…", done, action="copy", clip=path)

    def save(self) -> None:
        """Keep the chosen take or the copied recording as a narrator."""
        name = narrators.clean(self.name.text())
        mood = ""
        if self.way.currentIndex():
            clip, mood = self.clip, self.mood.currentData()
            text, lang = self.text.toPlainText().strip(), self.lang.currentData()
            if not text:
                self.library.status.setText("Write down the words of the recording.")
                return
        else:
            clip = self.takes[self.group.checkedId()]
            text, lang = self.made
        moods = narrators.recordings(name)
        question = ""
        if mood in moods:
            question = f"Replace the {mood} recording of {name}?"
        elif not mood and name in narrators.saved():
            question = f"Replace {name}?"
            if moods:
                question += " This also removes the recordings in other moods."
        if (
            question
            and QMessageBox.question(self, "Existing narrator", question)
            != QMessageBox.StandardButton.Yes
        ):
            return
        self.silence()
        narrators.save(name, clip, text, lang, mood)
        self.name.clear()
        self.reload(name)
        self.library.audio.list_voices()
        self.mood.setCurrentIndex(0)
        self.library.status.setText(
            f"Saved {name}. Choose it under Live voice in the reader."
        )

    def play_saved(self) -> None:
        """Play the recording of the selected narrator."""
        self.play(self.clips[self.current()])

    def read(self) -> None:
        """Let a speech model read a sample with the selected narrator."""
        name = self.current()
        clip = self.clips[name]
        lang = narrators.language(clip)
        text = narrators.SAMPLES.get(lang) or clip.with_suffix(".txt").read_text(
            encoding="utf-8"
        )

        def done(path: str) -> None:
            self.library.status.setText(f"{self.engine.currentText()} reads as {name}.")
            self.play(Path(path))

        self.ask(
            "Starting the speech model…",
            done,
            action="hear",
            engine=self.engine.currentData(),
            name=name,
            text=text,
            # Without a known language the one to read is the best guess.
            lang=lang or self.library.codes()[0],
        )

    def remove(self) -> None:
        """Delete the selected narrator after asking."""
        name = self.current()
        if (
            QMessageBox.question(
                self,
                "Remove narrator",
                f"Remove {name}? Book2Speech uses the same narrators.",
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.silence()
            narrators.remove(name)
            self.reload()
            self.library.audio.list_voices()
