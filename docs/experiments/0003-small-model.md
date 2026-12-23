# 0003: Does the small-model route work on Kaggle?

**Status:** passed on 24 December 2026, India time (2026-12-23T20:07:08Z). **Requirements:** PRD 7.5, 9.2, TRN-01, TRN-05, TRN-10, SRV-02 to SRV-04, the no-card path of 9.5, SEC-24, DATA-01.

## Question

Can one free Kaggle notebook train a LoRA adapter for Qwen3-4B, serve it with vLLM, and get a valid answer from it?

**It passes if** training finishes, vLLM serves the adapter, and at least one adapter answer is valid against the schema with exact quotes. The notebook also needs proof that the adapter was used.

20 training examples and 6 questions show only whether the route works. They say nothing about how good the model is.

## Method

[The notebook](../../packages/training/kaggle/phase0-small-model.ipynb) holds everything that it needs. `make kaggle-notebook` builds it from `packages/training`.

- **Data:** invented rules of made-up libraries, from fixed templates and a fixed seed. There are 14 training examples with an answer and 6 without, and 4 and 2 check questions. The two sets share no library, rule or question. No model wrote any of it. **It is thrown away after this test.** The real data follows TRN-01.
- **Model:** `Qwen/Qwen3-4B` at revision `1cfa9a7208912126459214e8b04321603b3df60c`. Each weight file must have its pinned SHA-256.
- **Training:** one T4, base weights in fp16, LoRA weights in fp32, rank 16, learning rate 2e-4, 20 steps. The script stops if an example is too long, if the loss covers more than the answer, or if the adapter didn't change.
- **Serving:** vLLM on 127.0.0.1, with the adapter given at start. Both models get the 6 questions, first with the schema and then without it.
- **Proof that the adapter is used:** `/v1/models` must list it, and the base model must give the same 6 texts when it is asked again. Then one of two things must be true:
  - At least one adapter text differs from the base model's.
  - On equal tokens before the first difference, a log-probability differs by more than 0.01, and by more than 10 times what the two rounds of the base model differ.

  **This check was changed after version 3.** The old one looked only at log-probabilities, and also compared the first different token. The two numbers there belong to different tokens. When each model is nearly certain of its own token, they look equal, so the old check missed an adapter that changed all 6 answers.

### Which versions are installed

The driver decides, from the CUDA version that `nvidia-smi` prints. The result records the choice.

| Highest CUDA version | Training | Serving |
|---|---|---|
| 13 or later | PyTorch 2.14.0, `--torch-backend=auto` | vLLM 0.35.0, `--torch-backend=auto` |
| 12, or not readable | PyTorch 2.14.0, `--torch-backend=cu126` | vLLM 0.32.0 from its `cu129` wheels |

vLLM's [installation page](https://docs.vllm.ai/en/v0.35.0/getting_started/installation/gpu.html) gives the vLLM versions. **PyTorch 2.14.0 has no build for CUDA 12.9**, so on an older driver `auto` could look for one that doesn't exist. It has one for 12.6.

### Checked before the run, and not checked

- PyPI's metadata says that the training packages fit together, and so do the packages of vLLM 0.35.0 and 0.32.0, for Python 3.12 on Linux with glibc 2.35.
- The indexes of PyTorch and vLLM for CUDA 12 weren't checked by a resolver. Those hosts are closed on the computer where this was written. Kaggle's driver supports CUDA 13, so the CUDA 12 choice has never run.
- Kaggle's help pages couldn't be read, so its menu names may differ from what is written here. The result file records the driver, Python version and disk space that version 4 had.
- The checker, the runner and the questions to vLLM are tested, the last against a small fake server. Before the runs, `train.py` and `download.py` had only been read, linted and compared with the source of the packages. **Versions 3 and 4 have since downloaded the model, trained and served on Kaggle's GPU,** and version 4 ran the corrected proof.

## How to run it

1. On [kaggle.com](https://www.kaggle.com), sign in. GPU and internet may need a verified phone number.
2. Choose **Create**, then **New Notebook**, then **File**, then **Import Notebook**. Upload `packages/training/kaggle/phase0-small-model.ipynb`.
3. In **Settings**, set **Accelerator** to **GPU T4 x2**. A P100 is too old for vLLM, and the notebook refuses it.
4. In **Settings**, turn **internet** on. Add no secret, token or dataset.
5. Choose **Save Version**, then **Save & Run All (Commit)**. You can close the page.
6. When it has finished, open the version. **The run can look successful on Kaggle and still have failed.** Look near the end for `THE ROUTE WORKS.` or `THE ROUTE DOESN'T WORK YET.`
7. Copy the text between the two marker lines, or download `phase0-small-model.json` from the **Output** tab. That tab also has `adapter/`, `logs/` and the two `-freeze.txt` files with every installed version.

If a step fails, the notebook shows the last 60 lines of its log, skips the other steps, and still prints the result.

## Attempts

| Kaggle version | Result dated | What happened |
|---|---|---|
| 1 | 2026-12-23T14:44:32Z | Stopped at "look". Internet was off in Kaggle's settings. |
| 2 | 2026-12-23T15:25:13Z | Both environments installed and saw the GPU (two T4s, CUDA 13.0, so vLLM 0.35.0). The model was downloaded and its hashes matched. Stopped at "train" after 29.4 seconds, because Transformers wanted kernels from Hugging Face and the step is offline. Fix: `USE_HUB_KERNELS=NO`. |
| 3 | 2026-12-23T16:29:54Z | Training finished (20 steps, 68.4 seconds, loss 0.889 to 0.0009), and so did serving. All 6 adapter answers differed from the base model's, but the check for the adapter failed, with a largest gap of 0.000112, because of the flaw described in Method. |
| 4 | 2026-12-23T20:07:08Z | **Passed**, with the corrected check for the adapter. |

We didn't change the result of version 3 by hand. The corrected check ran in version 4.

## Result

**The route works.** Every number here comes from version 4, in [small-model.json](../../results/phase-0/small-model.json).

| | Base model | Adapter |
|---|---|---|
| Valid against the schema, when it was enforced | 6 of 6 | 6 of 6 |
| Valid against the schema, when it wasn't enforced | 5 of 6 | 6 of 6 |
| Exact quotes, of 4 questions with an answer | 4 | 4 |
| Right refusals, of 2 | 0 | 2 |

The last two rows are the same with and without the schema. Without it, all 6 base answers were still valid JSON. The one that didn't fit the schema said that the answer was missing, but left out the other fields.

| Training | |
|---|---|
| Time for 20 steps | 67.0 seconds |
| Loss, first and last step | 0.8888 and 0.0009 |
| Peak GPU memory | 8,441 MiB allocated, 8,548 MiB reserved |

| Serving | Base model | Adapter | The adapter was slower by |
|---|---|---|---|
| Tokens per second, with the schema | 13.75 | 8.32 | 39% |
| Tokens per second, without it | 13.97 | 8.57 | 39% |

The server took 123.6 seconds to start, and used 13,385 MiB of GPU memory. These speeds are for one request at a time, with `--enforce-eager`. They aren't a load test.

**The proof that the adapter was used:** the server listed it, the base model repeated all 6 of its texts, and the adapter changed all 6. `largest_logprob_gap` is 0.0, so the proof rests on the different texts, not on the numbers. The texts differ from their second character on, so there was probably no equal token to compare.

### What it doesn't show

6 invented questions of the same kind as the training data say nothing about quality on RBI's rules. The low loss doesn't either: with 20 examples from fixed templates, it can be memory.

## Decision

Phase 7 uses Qwen3-4B with this route: LoRA in fp16 on a T4, vLLM, and `USE_HUB_KERNELS=NO`.
