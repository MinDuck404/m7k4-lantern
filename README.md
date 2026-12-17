# OptiBot Mini-Clone

A support panel for OptiSigns, backed by Gemini File Search. It answers questions from indexed Help Center articles and keeps four recent exchanges in the tab. It cannot modify an OptiSigns account.

## Try it without a key

With Python 3.12, run `python server.py --replay` and open [the local app](http://127.0.0.1:8765). Select the YouTube question. Replay serves the [recorded API answer](answer.png) from the [earlier 31-document Docker run](last-run.txt). Stop with Ctrl+C.

## Run live

Set `API_KEY` or `GEMINI_API_KEY` in your shell using a Gemini project with File Search access. [.env.sample](.env.sample) lists the names. Keep keys out of Git. API usage may incur charges.

```sh
python -m pip install -r requirements.txt
python -m unittest discover
python main.py
python assistant.py "How do I add a YouTube video?"
python server.py
```

Open the same local URL. Try pairing a screen, then ask a follow-up. **New chat** clears the conversation.

For Docker, export `API_KEY` first. The default command syncs once and exits.

```sh
docker build -t main.py .
docker run --rm -e API_KEY main.py
docker run --rm -p 127.0.0.1:8765:8765 -e API_KEY main.py python server.py
```

## Verify the pipeline

- **Ingestion.** `scraper.py` converts 30+ English Zendesk articles to Markdown in `articles/`. Gemini splits uploads into 200-token chunks with 20-token overlap to preserve context. Chunk counts are estimates. Run the sync twice. With unchanged hashes, all files should be skipped.
- **Deployment setup.** Push to a neutrally named GitHub repository. Add the Actions secret `API_KEY`. Run [Daily article sync](.github/workflows/daily.yml) manually under Actions, inspect the log and download the run artifact. The schedule is 02:00 UTC daily.
- **Reviewer check.** Try OptiBot in a trial account. In [Google AI Studio](https://aistudio.google.com/), use the exact `SYSTEM_PROMPT` in [assistant.py](assistant.py) and the indexed store if available. Ask the YouTube question and capture the cited result. The included screenshot is a local replay. AI Studio verification and cloud deployment are pending.
