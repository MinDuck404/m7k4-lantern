# OptiBot Mini-Clone

Click the robot in the lower-right corner to open OptiBot. The popup answers from indexed Help Center articles and sends up to four previous exchanges for context. It cannot change your OptiSigns account.

The [Python package](optibot/) handles scraping, search and chat. The [browser UI](web/), [tests](tests/) and [run evidence](evidence/) are separate. [Video walkthrough](https://github.com/MinDuck404/m7k4-lantern/releases/tag/v1.0.0) (UI replay, Studio check and cloud results).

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

For Docker, copy `.env.sample` to `.env` and fill in one key. Docker loads it with `--env-file`. Python alone reads shell variables. The sync command exits after one pass.

```sh
docker build -t main.py .
docker run --rm --env-file .env main.py
docker run --rm -p 127.0.0.1:8765:8765 --env-file .env main.py python -m optibot.server
```

## Verify the pipeline

- **Ingestion.** `python -m optibot.scraper` saves 30 English Zendesk articles plus five core guides in `articles/`, deduplicated by ID. Gemini uses 200-token chunks with 20-token overlap to retain context. The logged chunk count is estimated. Repeat `python main.py` to verify unchanged hashes skip uploads.
- **Daily sync.** [Job logs](https://github.com/MinDuck404/m7k4-lantern/actions/workflows/daily.yml) | [Verified manual run](https://github.com/MinDuck404/m7k4-lantern/actions/runs/50074805785) | [Downloaded summary](evidence/sync-summary.json). All 35 tests passed and 35 unchanged articles were skipped. The [workflow](.github/workflows/daily.yml) runs at 02:00 UTC daily. For a fork, set the Actions secret `API_KEY` and select **Run workflow**.
- **YouTube check.** [AI Studio screenshot](evidence/ai-studio.jpeg) shows the exact question with the [system instructions](optibot/assistant.py). The Playground used an excerpt of the indexed Markdown in chat history. The Python assistant separately queried Gemini File Search and cited [the same guide](https://support.optisigns.com/hc/en-us/articles/360051014713-How-to-Use-YouTube-with-OptiSigns).
