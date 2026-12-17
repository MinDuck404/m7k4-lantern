# OptiBot Mini-Clone

Click the robot in the lower-right corner to open OptiBot. The popup answers from indexed Help Center articles and sends up to four previous exchanges for context. It cannot change your OptiSigns account.

The [Python package](optibot/) handles scraping, search and chat. The [browser UI](web/), [tests](tests/) and [run evidence](evidence/) are separate. The MP4 is delivered separately from Git.

## Try it without a key

With Python 3.12, run `python -m optibot.server --replay` and open [the local app](http://127.0.0.1:8765). Select the YouTube question. This read-only mode shows the [saved answer](evidence/answer.png) from an [earlier 31-document run](evidence/last-run.txt). Stop with Ctrl+C before switching to live chat.

## Run live

Set `API_KEY` or `GEMINI_API_KEY` in your shell using a Gemini project with File Search access. [.env.sample](.env.sample) lists the names. Keep keys out of Git. API usage may incur charges.

```sh
python -m pip install -r requirements.txt
python -m unittest discover
python main.py
python -m optibot.assistant "How do I add a YouTube video?"
python -m optibot.server
```

Open the same URL, click the robot and type a question. Enter sends, Escape minimizes, and **New chat** clears the conversation.

For Docker, export `API_KEY` first. The default command syncs once and exits.

```sh
docker build -t main.py .
docker run --rm -e API_KEY main.py
docker run --rm -p 127.0.0.1:8765:8765 -e API_KEY main.py python -m optibot.server
```

## Verify the pipeline

- **Ingestion.** `python -m optibot.scraper` saves 30 English Zendesk articles plus five core guides in `articles/`, deduplicated by ID. Gemini uses 200-token chunks with 20-token overlap to retain context. The logged chunk count is estimated. Repeat `python main.py` to verify unchanged hashes skip uploads.
- **Deployment setup.** Push to a neutrally named GitHub repo. Under Settings → Secrets and variables → Actions, add `API_KEY`. Select Actions → [Daily article sync](.github/workflows/daily.yml) → Run workflow. Inspect the logs and download `daily-sync-summary`. The job runs daily at 02:00 UTC.
- **Reviewer check.** Compare with OptiBot in a trial account. In [Google AI Studio](https://aistudio.google.com/), use the same project, the exact `SYSTEM_PROMPT` from [assistant.py](optibot/assistant.py) and the `m7k4-lantern` store if available. Ask the YouTube question and capture the cited answer. AI Studio and cloud runs are pending.
