import os
import sys
import tempfile
from typing import ByteString, Dict, Optional

import click
import sentry_sdk
import whisper
from flask import Flask, request
from flask_executor import Executor
from zammad_py import ZammadAPI

sentry_sdk.init(
    dsn="https://961bd35ac2e74f80a1bcc306aa0f2294@glitchtip.eduardbaer.de/2",
    traces_sample_rate=0.01,  # 1% of transactions — adjust to your needs
    auto_session_tracking=False,  # GlitchTip does not support sessions
    # enable_logs=True,  # Opt-in: send logs to GlitchTip (uses disk space)
)

app = Flask(__name__)
executor = Executor(app)


def get_zammad_client() -> ZammadAPI:
    zammad_url = app.config["ZAMMAD_URL"]
    zammad_token = app.config["ZAMMAD_TOKEN"]

    return ZammadAPI(url=f"{zammad_url}/api/v1/", http_token=zammad_token)


def find_audio_attachment(article: Dict) -> Optional[Dict]:
    for attachment in article["attachments"]:
        mime_type = attachment["preferences"]["Mime-Type"]
        if mime_type.startswith("audio") and attachment["size"] != "0":
            return attachment

    return None


def transcribe(audio: ByteString) -> str:
    fd, filename = tempfile.mkstemp()
    try:
        with os.fdopen(fd, "w+b") as f:
            f.write(audio)

        model = whisper.load_model(app.config["WHISPER_MODEL"])
        result = model.transcribe(filename)

    finally:
        os.remove(filename)

    text = result["text"]
    if isinstance(text, str):
        return text
    return "transcription failed"


def create_comment(zammad: ZammadAPI, ticket_id: int, text: str):
    header = app.config["COMMENT_HEADER"]
    warning = app.config["COMMENT_WARNING"]

    params = {
        "ticket_id": ticket_id,
        "body": f"""<h3>{header}</h3>

            <blockquote>{text}</blockquote>
            <p><small>{warning}</small></p>""",
        "content_type": "text/html",
        "type": "note",
        "internal": True,
        "sender": "Agent",
    }

    zammad.ticket_article.create(params)


def process_ticket(ticket):
    attachment = find_audio_attachment(ticket["article"])
    if attachment is None:
        print(f"No valid audio attachment in ticket {ticket['ticket']['number']}")
        return

    zammad = get_zammad_client()
    audio_bytes = zammad.ticket_article_attachment.download(
        id=attachment["id"],
        article_id=ticket["article"]["id"],
        ticket_id=ticket["ticket"]["id"],
    )

    text = transcribe(audio_bytes)
    create_comment(zammad, ticket["ticket"]["id"], text)
    print(f"Added transcription for ticket {ticket['ticket']['number']}")


@app.route("/webhook", methods=["POST"])
def webhook():
    data = request.get_json()
    executor.submit(process_ticket, data)
    return "lets go"


@app.route("/health")
def health():
    return "OK"


@click.command()
@click.option("--serve", default=False, is_flag=True, help="Serve app")
@click.option("--debug", default=False, is_flag=True, help="Run in debug mode")
@click.option("--zammad-url", envvar="ZAMMAD_URL", help="Zammad URL")
@click.option("--zammad-token", envvar="ZAMMAD_TOKEN", help="Zammad token")
@click.option("--whisper-model", envvar="WHISPER_MODEL", default="turbo", help="Whisper model to use")
@click.option("--comment-header", envvar="COMMENT_HEADER", default="Audio Transcription")
@click.option("--comment-warning", envvar="COMMENT_WARNING", default="Automatic transcription may contain errors.")
def main(serve, debug, zammad_url, zammad_token, whisper_model, comment_header, comment_warning):
    # note: possible race condition: we need to make sure that the config in the app object is set
    app.config["ZAMMAD_URL"] = zammad_url
    app.config["ZAMMAD_TOKEN"] = zammad_token
    app.config["WHISPER_MODEL"] = whisper_model
    app.config["COMMENT_HEADER"] = comment_header
    app.config["COMMENT_WARNING"] = comment_warning

    if serve:
        app.run(host="0.0.0.0", debug=debug)


if __name__ == "__main__":
    main()
