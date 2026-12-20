import os
import tempfile
from datetime import datetime
from typing import ByteString, Dict, Optional

import click
import sentry_sdk
import uvicorn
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


def process_ticket(ticket_id: int):
    """
    Find first article (first "comment"), check for WAV attachment and run it through Whisper.

    Technically, the webhook payload contains all this information, but when using --run-once, we need to query all of
    it via the REST API anyway.
    Instead of trying to replicate the webhook payload, it's easier to just use the REST API in all cases.

    :param ticket_id: ID of the ticket to be processed
    """

    zammad = get_zammad_client()

    first_article = zammad.ticket.articles(ticket_id)[0]

    attachment = find_audio_attachment(first_article)
    if attachment is None:
        print(f"No valid audio attachment in ticket {ticket_id}")
        return

    audio_bytes = zammad.ticket_article_attachment.download(
        id=attachment["id"],
        article_id=first_article["id"],
        ticket_id=ticket_id,
    )

    transcribe_start = datetime.now()
    text = transcribe(audio_bytes)
    transcribe_end = datetime.now()

    processing_time = transcribe_end - transcribe_start

    if app.debug:
        print(f"Processing time: {processing_time}")

    if app.config["SKIP_COMMENT"]:
        print("Transcription:", text)
    else:
        create_comment(zammad, ticket_id, text)
        print(f"Added transcription for ticket {ticket_id}")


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
@click.option("-R", "--run-once", type=int, required=False, help="Run once on specified ticket")
@click.option("--debug", default=False, is_flag=True, help="Run in debug mode")
@click.option("--zammad-url", envvar="ZAMMAD_URL", help="Zammad URL")
@click.option("--zammad-token", envvar="ZAMMAD_TOKEN", help="Zammad token")
@click.option("--whisper-model", envvar="WHISPER_MODEL", default="turbo", help="Whisper model to use")
@click.option("--comment-header", envvar="COMMENT_HEADER", default="Audio Transcription")
@click.option("--comment-warning", envvar="COMMENT_WARNING", default="Automatic transcription may contain errors.")
@click.option("--skip-comment", envvar="SKIP_COMMENT", is_flag=True, help="Skip creation of comment")
@click.option("--use-uvicorn", envvar="USE_UVICORN", is_flag=True, help="Use production-grade Uvicorn server")
def main(serve, debug, run_once: int, zammad_url, zammad_token, whisper_model, comment_header, comment_warning, skip_comment, use_uvicorn):
    if sum(map(int, map(bool, [serve, run_once]))) != 1:
        raise click.UsageError("Specify exactly one run option")

    app.debug = debug

    # note: possible race condition: we need to make sure that the config in the app object is set
    app.config["ZAMMAD_URL"] = zammad_url
    app.config["ZAMMAD_TOKEN"] = zammad_token
    app.config["WHISPER_MODEL"] = whisper_model
    app.config["COMMENT_HEADER"] = comment_header
    app.config["COMMENT_WARNING"] = comment_warning
    app.config["SKIP_COMMENT"] = skip_comment

    if serve:
        if not use_uvicorn:
            app.run(host="0.0.0.0", debug=debug)
        else:
            uvicorn.run(app, interface="wsgi", host="0.0.0.0", port=5000)

    elif run_once:
        process_ticket(run_once)


if __name__ == "__main__":
    main()
