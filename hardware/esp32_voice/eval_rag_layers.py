"""Suy luận XLM-R từ cache. Mỗi lần chỉ gắn trọng số của một lớp vào phép forward."""
from pathlib import Path

import torch
from safetensors import safe_open
from torch.func import functional_call
from transformers import AutoConfig, AutoModel, AutoModelForSequenceClassification, AutoTokenizer
from transformers.modeling_attn_mask_utils import _prepare_4d_attention_mask_for_sdpa
from transformers.models.xlm_roberta.modeling_xlm_roberta import create_position_ids_from_input_ids


class LocalXLMR:
    def __init__(self, folder: Path, device: str, classifier: bool):
        cfg = AutoConfig.from_pretrained(folder, local_files_only=True)
        if cfg.model_type != 'xlm-roberta' or classifier and cfg.num_labels != 1:
            raise ValueError('Công cụ cần đúng kiến trúc XLM-R của Emily')
        factory = AutoModelForSequenceClassification if classifier else AutoModel
        with torch.device('meta'):
            self.model = factory.from_config(cfg, attn_implementation='sdpa').eval()
        self.body = self.model.roberta if classifier else self.model
        self.prefix = 'roberta.' if classifier else ''
        self.classifier = classifier
        self.file = folder / 'model.safetensors'
        self.device = device
        self.dtype = torch.float16 if device.startswith('cuda') else torch.float32

    def _parameters(self, src, module, prefix, omit=()):
        return {name: src.get_tensor(prefix + name).to(device=self.device, dtype=self.dtype)
                for name, _ in module.named_parameters() if name not in omit}

    def _embed(self, src, batches):
        prefix = self.prefix + 'embeddings.'
        table = src.get_slice(prefix + 'word_embeddings.weight')
        emb = self.body.embeddings
        params = self._parameters(src, emb, prefix, omit=('word_embeddings.weight',))
        states = []
        for batch in batches:
            ids = batch['input_ids']
            # Bảng từ vựng chiếm phần lớn checkpoint. Chỉ đọc các hàng thực sự dùng.
            vocab, inverse = ids.unique(return_inverse=True)
            rows = torch.stack([table[index] for index in vocab.tolist()])
            words = rows[inverse].to(self.device, self.dtype)
            positions = create_position_ids_from_input_ids(ids, emb.padding_idx, 0).to(self.device)
            hidden = functional_call(emb, params, (), {
                'inputs_embeds': words, 'position_ids': positions,
                'token_type_ids': torch.zeros_like(positions)})
            states.append(hidden)
        return states

    @torch.inference_mode()
    def forward(self, batches):
        masks = [batch['attention_mask'].to(self.device) for batch in batches]
        attention = [_prepare_4d_attention_mask_for_sdpa(mask, self.dtype) for mask in masks]
        with safe_open(str(self.file), framework='pt', device='cpu') as src:
            states = self._embed(src, batches)
            for index, layer in enumerate(self.body.encoder.layer):
                params = self._parameters(src, layer, f'{self.prefix}encoder.layer.{index}.')
                for i, hidden in enumerate(states):
                    states[i] = functional_call(layer, params, (hidden,), {'attention_mask': attention[i]})[0]
                del params
            if self.classifier:
                head = self.model.classifier
                params = self._parameters(src, head, 'classifier.')
                result = [functional_call(head, params, (h,))[:, 0].sigmoid() for h in states]
            else:
                # truro7/vn-law-embedding: lấy trung bình các token có mặt rồi chuẩn hóa L2.
                result = []
                for hidden, mask in zip(states, masks):
                    weights = mask.unsqueeze(-1).to(self.dtype)
                    mean = (hidden * weights).sum(1) / weights.sum(1).clamp_min(1e-9)
                    result.append(torch.nn.functional.normalize(mean))
        return torch.cat(result).float().cpu()


class TextModel:
    """Token hóa như SentenceTransformer/CrossEncoder, giữ thứ tự đầu vào."""
    def __init__(self, folder, device, *, classifier, max_length, batch_size):
        self.encoder = LocalXLMR(folder, device, classifier)
        self.tokenize = AutoTokenizer.from_pretrained(folder, local_files_only=True)
        self.batch_size = batch_size
        self.max_length = max_length
        self.classifier = classifier
        self.cache = {}

    def predict(self, inputs, **kwargs):
        inputs = list(inputs)
        missing = list(dict.fromkeys(x for x in inputs if x not in self.cache))
        # Gộp vài minibatch vào một lượt đọc checkpoint. Giữ giới hạn batch của rag_hybrid.
        for start in range(0, len(missing), 8 * self.batch_size):
            items = missing[start:start + 8 * self.batch_size]
            batches = []
            for pos in range(0, len(items), self.batch_size):
                group = items[pos:pos + self.batch_size]
                columns = zip(*group) if self.classifier else [group]
                args = [[s.strip() for s in col] for col in columns]
                batches.append(self.tokenize(*args, padding=True, truncation='longest_first',
                                             max_length=self.max_length, return_tensors='pt'))
            values = self.encoder.forward(batches).tolist()
            self.cache.update(zip(items, values))
        return [self.cache[x] for x in inputs]
