# Ask the guides

Type a question and Studio answers with excerpts from its own guides, copied word for word, each with a link to its section. This needs no network and no language model. The guides explain units, evidence, uncertainty, models and results for civilian aircraft systems education. The tutor does not design aircraft, and it does not read, change or run your project.

## Ask a question

1. Open **Help → Ask the guides…**.
2. Type a question in English, such as "What does RMSE mean?", and press Enter or select **Ask**. A question may have up to 500 characters.
3. Read the excerpts. There are at most five, the best match first. "[…]" marks text that an excerpt leaves out.
4. Select the link under an excerpt's heading to open the guide at that section.

If the guides hold too little of the question, Studio says **Not covered** and shows no excerpt. Try the name of a quantity, a setting or a file. Studio compares words, not meanings: "errors" finds "error" and "aerofoil" finds "airfoil", but a different word for the same thing finds nothing.

Studio keeps no record of your questions.

## Ask a model to explain the excerpts

This is optional, and it is off each time the window opens. You need a model server: a program on your computer such as Ollama, or an online service with your own key. Studio installs no model and no server.

1. Select **Ask a model to explain the excerpts**.
2. Choose the **Interface**: the OpenAI-compatible chat completions that Ollama and other servers offer, or Anthropic's Messages API.
3. Type the **Server address**, or leave it empty for the address shown in grey. For the OpenAI-compatible interface that is Ollama's own on your computer, `http://127.0.0.1:11434/v1`.
4. Type the name of the **Model**.
5. If the server needs a key, store it in an environment variable before you start Studio, and type the variable's name, not the key. Studio reads the key for each request. It does not store, show or log it.
6. For a server outside your computer, select **Send the next question and its excerpts to a server outside this computer**. The box clears after each question. Without it, nothing is sent. The address must start with `https://`.

Studio sends the model's name, the question, the excerpts and a fixed instruction, and nothing else. It does not follow redirects, waits at most 120 s and reads at most 256 kB. The excerpts appear at once. While the model works you can read them, ask another question or close the window. The last two give up the request.

### What Studio checks

The model's text appears above the excerpts, under the heading **Written by a model and not verified**, only if it passes this check:

- Every sentence cites at least one of the excerpts by its ID in square brackets, and no other ID occurs.
- Every number in a sentence occurs in the excerpts that the sentence cites. This holds for digits and for words such as three, eightfold, doubled or four million, but not for "one". A number in several parts, such as 1/4, 10³ or ninety-five, must be written as it is there. A minus sign may be missing, as in "falls by 1 °C".
- Every power of a unit or a symbol, such as mm² or V², occurs in the excerpts that the sentence cites.
- Every name with a dot in it, such as `drag-polar.md`, occurs in the excerpts that the sentence cites. So does a bare web address such as `example.com`.
- The text is complete, has at most 2,000 characters and holds no `://` or `www.`.

Otherwise Studio gives the reason and shows the excerpts alone. It does the same when the server cannot be reached, refuses the key or sends something else.

**The check cannot tell whether a sentence is true.** On 16 December 2026 a small local model, `qwen3:1.7b` in Ollama 0.40.22, got ten of the questions described below. Studio found one of them not covered and asked the model the other nine. All nine replies passed the check as it was then. Read against their excerpts, four of the nine held a wrong or misleading statement. One explained the unit kgf as kilo-newtons, although kgf is kilogram-force. Another said that the pack power determines the battery energy. A fifth cited a section that does not say what it was cited for. In a repeat of the first question, the model misspelled an ID and its text was withheld. Use an explanation to find your way in the excerpts, and quote the excerpts.

The same model then got all 54 questions below that a guide answers. Studio found five of them not covered. Of the other 49 replies, 36 passed the check and 13 were withheld: seven cited an ID that no excerpt has, four held a number that is not in the excerpts they cite, one held a formula with V² that the section it cites does not have, and one had a sentence without a source.

Anthropic's service, other online services and servers other than Ollama have not been tried. Their rules were tested against stand-ins.

## Ask from the command line

In a source checkout or with an installed copy:

```text
python -m aerostudio.tutor "What does RMSE mean?"
python -m aerostudio.tutor "What does RMSE mean?" --json
python -m aerostudio.tutor "What does RMSE mean?" --model qwen3:1.7b
python -m aerostudio.tutor "What does RMSE mean?" --model NAME --provider anthropic --key-variable ANTHROPIC_API_KEY --allow-remote
```

`--server` gives another address. `--allow-remote` holds for that one command.

| Exit status | Meaning |
| --- | --- |
| 0 | Excerpts were found. With `--model`, the explanation passed the check. |
| 1 | The guides do not cover the question, or `--check-manifest` found a difference. |
| 2 | The question, an option, a guide or the manifest cannot be used. |
| 3 | Excerpts were found, but no explanation is shown. The output gives the reason. |

`--json` prints one object, in ASCII, so that no console changes a character of an excerpt:

| Field | Content |
| --- | --- |
| `format` | `aerostudio.tutor.v1` |
| `question` | The question on one line |
| `status` | `found` or `not_covered` |
| `excerpts` | For each excerpt: `id`, `title` of the guide, `heading`, `path`, `sha256` of the whole section, and `text` |
| `explanation` | `null` without `--model`. Otherwise `status` (`shown` or `withheld`), `label`, `model`, `text` and `reason` |
| `left_out` | The IDs of sections that differ from the manifest |
| `limitations` | What to keep in mind, in sentences |

## Which guides it quotes

The tutor quotes 28 guides, those about models, evidence, data, experiments and results. `GUIDES` in `aerostudio/tutor.py` lists them. It leaves out plans, reviews, market research, release notes, licences and this guide.

The file `aerostudio/data/tutor-manifest.json` lists every section of these guides with its SHA-256. A section that differs from the manifest is not quoted, and the answer names it. This shows that a guide changed after the manifest was made. It is not a signature: whoever can edit a guide can also rebuild the manifest.

After editing one of the guides in a source checkout, rebuild the manifest and commit both. The tests fail until you do.

```text
python -m aerostudio.tutor --build-manifest
python -m aerostudio.tutor --check-manifest
```

Questions, guides and replies are data. Nothing in them is run or followed, and the tutor opens no file other than the guides and the manifest.

## How it chooses excerpts

Each section is split into paragraphs, list items, table rows and code blocks, and an excerpt is a run of these with at most 1,200 characters. A single paragraph or table row that is longer is cut around the sentence that shares most words with the question, and a row keeps its table's header. […] marks every place where text is left out. The BM25 formula scores the excerpts: a word of the question counts for more the rarer it is in the guides, and for more in a heading than in the text. Words that stay side by side count for a little more. If a question asks what something is, a heading, list item or table row with that name counts for much more. Each section enters with its best excerpt, equal scores are ordered by ID, and the same question always gives the same answer.

Studio answers only if one of the best five excerpts, with its heading and its guide's title, holds at least 45 % of the question's words, weighted by rarity. Further excerpts need at least 40 % of the best score.

## How often it is right

On 16 December 2026 the tutor was measured on the guides of that day with 78 questions, written from the guides' headings before any ranking was tried: 54 that the guides answer and 24 that they do not. One half was used to choose the numbers in the ranking. The other half was held out and measured once, after these numbers were fixed.

| Result | Tuning half | Held-out half |
| --- | --- | --- |
| A right section comes first | 20 of 27 (74 %) | 17 of 27 (63 %) |
| A right section is among the excerpts | 26 of 27 (96 %) | 23 of 27 (85 %) |
| A question that the guides do not cover is refused | 11 of 12 (92 %) | 10 of 12 (83 %) |

The held-out half is the fairer estimate. Four of its questions were refused although a guide answers them, for example "How accurate was the predicted cutoff time after the cell was cycled?" and "May I use the AtlantikSolar flight data commercially?". Two got excerpts that do not answer them: "Write my lab report for me." and "Set the wing area to 3 square metres and run the simulation.". The author of the tutor wrote the questions and knew the guides, so questions by students may do worse.

So read the excerpt before you rely on it, and take **Not covered** as "not found", not as "not in the guides". The questions and the lowest results that the tests accept are in `tests/test_tutor.py`.

## What it leaves out

- The explanations in the model inspector. They are written for each project and run, so they have no fixed text to check and quote.
- Your projects, runs, records and reports, and any calculation.
- Languages other than English.
