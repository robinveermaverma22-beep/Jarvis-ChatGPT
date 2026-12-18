
__version__ = "1.0.0"

from kivy.app import App
from kivy.lang import Builder
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.uix.button import Button
from kivy.core.window import Window

Window.clearcolor = (0.015, 0.025, 0.07, 1)

class JarvisApp(App):

    def build(self):
        root = BoxLayout(
            orientation="vertical",
            padding=25,
            spacing=20
        )

        title = Label(
            text="[ J.A.R.V.I.S ]",
            font_size="30sp",
            color=(0.1, 0.75, 1, 1),
            size_hint_y=0.2
        )

        status = Label(
            text="SYSTEM ONLINE\n\nHello Robin. I am ready.",
            font_size="19sp",
            color=(0.3, 0.85, 1, 1)
        )

        self.output = status

        self.message = TextInput(
            hint_text="Talk to JARVIS...",
            multiline=False,
            size_hint_y=0.13,
            font_size="18sp"
        )

        send = Button(
            text="SEND COMMAND",
            size_hint_y=0.15,
            background_color=(0.0, 0.35, 0.8, 1),
            font_size="18sp"
        )

        send.bind(on_press=self.send_message)

        root.add_widget(title)
        root.add_widget(status)
        root.add_widget(self.message)
        root.add_widget(send)

        return root

    def send_message(self, instance):
        text = self.message.text.strip()

        if text:
            self.output.text = (
                "ROBIN: " + text +
                "\n\nJARVIS: Interface ready. AI connection coming next."
            )
            self.message.text = ""

if __name__ == "__main__":
    JarvisApp().run()
