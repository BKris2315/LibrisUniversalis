# Model guide

[Home](../README.md) · [User guide](guide.md) · [Language codes](../README.md#languages) · [Licensing](licensing.md)

## Choose a model

| Hardware starting point | CLI option | Setup |
| --- | --- | --- |
| CPU | `opus` | Small, pair-specific [OPUS-MT](https://huggingface.co/Helsinki-NLP/opus-mt-en-es). A direct model must exist under `Helsinki-NLP/opus-mt-SOURCE-TARGET`. |
| CPU or modest GPU | `nllb-600m`, `nllb-1.3b` | Multilingual [NLLB-200](https://huggingface.co/facebook/nllb-200-distilled-600M), CC BY-NC 4.0, intended for research. |
| Larger GPU | `nllb-3.3b` | Same language mapping with larger weights. |
| Modest to high memory | `gemma-4b`, `gemma-12b`, `gemma-27b` | [TranslateGemma](https://ollama.com/library/translategemma) via Ollama. Model downloads are approximately 3.3, 8.1 and 17 GB respectively. Budget additional memory for inference. |
| Quantized CPU through high-end GPU | `hy-mt3` | [Tencent Hy-MT3](https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF) via llama.cpp. Select 1.8B, 7B or 30B-A3B weights when starting the server. |

Check the individual model terms before use. The models have different licenses and language coverage. Test a representative chapter before choosing a model for an entire book.

## OPUS and NLLB

For OPUS, substitute the [two language codes](../README.md#languages) in the repository name. English to Spanish uses [Helsinki-NLP/opus-mt-en-es](https://huggingface.co/Helsinki-NLP/opus-mt-en-es). Spanish to English needs a separate `opus-mt-es-en` model. The app does not pivot through a third language. If the direct model is missing, try NLLB where its license permits.

OPUS and NLLB run in the app. `--device auto` uses CUDA when available and otherwise CPU. Force `cpu` or `cuda` as needed. For offline use, pass `--weights /path/to/model` pointing to a complete compatible Transformers model and tokenizer directory.

## TranslateGemma

TranslateGemma requires [Ollama](https://ollama.com/download) on this computer. Open the Ollama app or start its service. Run `ollama list` in a terminal to check the connection. If it cannot connect, run `ollama serve` and leave that terminal open. Run the remaining commands in a second terminal.

Download the selected model once with `ollama pull`. Skip that command when `ollama list` already shows the tag. Substitute the corresponding size in both commands to change variants.

```bash
ollama pull translategemma:4b
libris translate examples/story.txt --source en --target es --model gemma-4b --output gemma
```

In the desktop app select **TranslateGemma · 4B**. Ollama chooses the device. Run `ollama ps` during translation to see which processor it uses.

- **Connection refused** means Libris could not reach the server on `127.0.0.1:11434`. Start the service before trying to pull weights. For a Linux user service, use `systemctl --user start ollama`.
- **Model unavailable** means the server responded but the selected tag is missing. Run `ollama pull translategemma:4b` for the 4B variant.
- **Server error** includes Ollama’s response. For memory issues, close other GPU-heavy apps and try the 4B variant.

## Hy-MT3

Hy-MT3 requires a [llama.cpp](https://github.com/ggml-org/llama.cpp) build supporting your chosen GGUF. Start the server with the downloaded file in one terminal, then run Libris in another.

```bash
llama-server -m path/to/model.gguf --alias hy-mt3 --host 127.0.0.1 --port 8080 -c 4096 -np 1
libris translate examples/story.txt --source en --target es --model hy-mt3 --output tencent
```

Keep `-c 4096 -np 1`. Without these limits, llama-server can reserve memory for the full context of the model. In a CPU test, the 1.8B model then used about 10 GB of RAM instead of 2 GB and ran the computer out of memory.

For these server models, configure GPU offload and memory in the server. Libris sends each passage to the local chat endpoint on port 11434 or 8080. Use a trusted local server and local weights.
