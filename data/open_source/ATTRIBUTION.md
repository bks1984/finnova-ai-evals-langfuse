# Data attribution

- `banking77_finnova_sample.jsonl`: a sample of queries from **BANKING77** by PolyAI
  (Casanueva, Temčinas, Gerz, Henderson, Vulić, 2020, "Efficient Intent Detection with Dual Sentence Encoders"),
  licensed **CC BY 4.0** (https://creativecommons.org/licenses/by/4.0/). The texts are unchanged; a `finnova_topic`
  field was added to map each intent to the FinNova knowledge base. Fetched with `scripts/fetch_open_datasets.py`.
- Bitext Retail Banking LLM Chatbot Training Dataset (CDLA-Sharing-1.0): optional. It is fetched locally by the
  same script and **not redistributed** in this repository (git-ignored).
- `data/knowledge_base/` and `data/customers.json` are synthetic and written for this project. FinNova and its
  customers are fictional.
