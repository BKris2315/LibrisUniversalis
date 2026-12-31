"""Optional local multilingual paragraph comparison."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from . import catalog, reader

if TYPE_CHECKING:
    import numpy as np

BASE = "https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2/resolve/e8f8c211226b894fcb81acc59f3b34ba3efd5f42/"
FILES = {
    "tokenizer.json": "667c829162f26c89e8c8d0a64a3ef2cf8ef82a4ace41f62ae9124f0ef396c849ce16fe517b8a71fe985daf43e6e37c48f9e3db053375afd468991b745e77c12d",
    "onnx/model_quint8_avx2.onnx": "c2623fa2e61459b5074ff450ebc8ff78fb3d8b4ee57d83be57d4040b8e34fdad93671497920e2694f8c3140acc56d3bfa1da23d946c678fa75e093f362a0d3bf",
}


def paths() -> list[Path]:
    """Return where the tokenizer and the model are stored."""
    return [
        reader.LIBRARY / "models" / "minilm" / name.split("/")[-1] for name in FILES
    ]


class Encoder:
    """Multilingual MiniLM sentence encoder running on the CPU."""

    def __init__(self) -> None:
        """Load the model, downloading it on first use."""
        try:
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError as e:
            raise ValueError(
                "Install the pair extra or turn off Compare meaning."
            ) from e
        tokenizer, model = [
            catalog.download(BASE + key, path, checksum=FILES[key])
            for key, path in zip(FILES, paths())
        ]
        self.tokenizer = Tokenizer.from_file(str(tokenizer))
        self.tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
        self.tokenizer.enable_truncation(max_length=128)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 3
        self.session = ort.InferenceSession(
            str(model), options, providers=["CPUExecutionProvider"]
        )

    def embed(self, texts: list[str]) -> np.ndarray:
        """Return one unit vector per text."""
        import numpy as np

        # Batch similar lengths to avoid padding dialogue to the longest paragraphs.
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        texts = [texts[i] for i in order]
        result = []
        for start in range(0, len(texts), 12):
            batch = self.tokenizer.encode_batch(texts[start : start + 12])
            ids = np.asarray([x.ids for x in batch], dtype=np.int64)
            mask = np.asarray([x.attention_mask for x in batch], dtype=np.int64)
            hidden = self.session.run(
                None,
                {
                    "input_ids": ids,
                    "attention_mask": mask,
                    "token_type_ids": np.zeros_like(ids),
                },
            )[0]
            result.append(
                (hidden * mask[:, :, None].astype(np.float32)).sum(1)
                / mask.sum(1, keepdims=True)
            )
        return unit(np.vstack(result).astype(np.float32))[np.argsort(order)]

    def similarities(
        self, left: list[str], right: list[str]
    ) -> dict[tuple[int, int], np.ndarray]:
        """Compare groups of neighbouring paragraphs from both editions.

        Returns:
            A similarity matrix for each group size in ``catalog.GROUPS``.
        """
        import numpy as np

        a, b = np.split(self.embed(left + right), [len(left)])

        def groups(x: np.ndarray, n: int) -> np.ndarray:
            return unit(sum(x[i : len(x) - n + i + 1] for i in range(n)))

        return {
            (m, n): groups(a, m) @ groups(b, n).T
            for m, n in catalog.GROUPS
            if len(a) >= m and len(b) >= n
        }


def unit(x: np.ndarray) -> np.ndarray:
    """Scale each row to length one."""
    import numpy as np

    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-8)
