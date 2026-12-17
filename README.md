# OptiSigns Help Assistant

Scrapes 30+ OptiSigns support articles into Markdown and syncs changed files to Gemini File Search. The assistant answers from those files with article URL citations.

Open [demo.html](demo.html) in a browser for a guided replay of the saved Gemini answer. The three walkthrough images load from the OptiSigns Help Center.

## Run locally

Requires Python 3.12 and a Gemini API key. Install dependencies and set `API_KEY` (or `GEMINI_API_KEY`) in your shell:

```sh
python -m pip install -r requirements.txt
export API_KEY=your-gemini-api-key
python main.py
python assistant.py "How do I add a YouTube video?"
python -m unittest discover
```

In PowerShell, set the key with `$env:API_KEY = "your-gemini-api-key"`.

Run the one-shot sync in Docker:

```sh
docker build -t optisigns-help .
docker run --rm -e API_KEY=your-gemini-api-key optisigns-help
```

## Design and operations

`main.py` runs `scraper.py` and passes its Markdown paths to `assistant.py`. The assistant updates the remote store by article hash, then uses Gemini File Search to answer questions. Uploads request 200-token chunks with 20-token overlap. Gemini does not return an exact chunk count, so logs estimate it using about 1.3 tokens per word.

GitHub Actions runs [daily.yml](.github/workflows/daily.yml) at 02:00 UTC and supports manual runs. Add `API_KEY` as a repository secret. The local Gemini API run is recorded in [last-run.txt](last-run.txt), with its cited YouTube answer in [answer.png](answer.png). This is local API evidence; AI Studio verification and cloud deployment remain pending.
