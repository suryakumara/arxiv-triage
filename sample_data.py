"""Adapter: an offline catalog of real arXiv papers.

Implements the same PaperSource port as ArxivApiSource, so the app works when
the arXiv API is unreachable (e.g. some networks get HTTP 403). The arXiv IDs
are real, so "Download" still fetches the real PDF from arxiv.org.
Abstracts here are short one-line descriptions, not the papers' own abstracts.
"""
from __future__ import annotations

import re
from datetime import date

from domain import ArxivPaper, RelevanceScorer, SearchQuery, title_similarity, words

# (id, title, authors, description, published, categories)
_CATALOG = [
    ("1706.03762v7", "Attention Is All You Need", ["Ashish Vaswani", "Noam Shazeer", "Niki Parmar", "Jakob Uszkoreit"],
     "Introduces the Transformer, a sequence model based only on attention for machine translation.", date(2017, 6, 12), ["cs.CL", "cs.LG"]),
    ("1810.04805v2", "BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding",
     ["Jacob Devlin", "Ming-Wei Chang", "Kenton Lee", "Kristina Toutanova"],
     "Bidirectional transformer language model pre-training for natural language understanding tasks.", date(2018, 10, 11), ["cs.CL"]),
    ("1512.03385v1", "Deep Residual Learning for Image Recognition", ["Kaiming He", "Xiangyu Zhang", "Shaoqing Ren", "Jian Sun"],
     "Residual connections make very deep convolutional networks trainable for image recognition.", date(2015, 12, 10), ["cs.CV"]),
    ("1412.6980v9", "Adam: A Method for Stochastic Optimization", ["Diederik P. Kingma", "Jimmy Ba"],
     "An adaptive learning-rate optimizer for stochastic gradient-based training of neural networks.", date(2014, 12, 22), ["cs.LG"]),
    ("2005.14165v4", "Language Models are Few-Shot Learners", ["Tom B. Brown", "Benjamin Mann", "Nick Ryder", "Melanie Subbiah"],
     "A very large language model (GPT-3) performs tasks from a few examples given in the prompt.", date(2020, 5, 28), ["cs.CL"]),
    ("1406.2661v1", "Generative Adversarial Networks", ["Ian J. Goodfellow", "Jean Pouget-Abadie", "Mehdi Mirza", "Bing Xu"],
     "A generator and a discriminator network are trained against each other to generate data.", date(2014, 6, 10), ["stat.ML", "cs.LG"]),
    ("2010.11929v2", "An Image is Worth 16x16 Words: Transformers for Image Recognition at Scale",
     ["Alexey Dosovitskiy", "Lucas Beyer", "Alexander Kolesnikov", "Dirk Weissenborn"],
     "A vision transformer applied to sequences of image patches for image recognition.", date(2020, 10, 22), ["cs.CV", "cs.LG"]),
    ("1704.04861v1", "MobileNets: Efficient Convolutional Neural Networks for Mobile Vision Applications",
     ["Andrew G. Howard", "Menglong Zhu", "Bo Chen", "Dmitry Kalenichenko"],
     "Lightweight convolutional networks for mobile and edge devices using depthwise separable convolutions.", date(2017, 4, 17), ["cs.CV"]),
    ("1312.6114v11", "Auto-Encoding Variational Bayes", ["Diederik P. Kingma", "Max Welling"],
     "The variational autoencoder: efficient inference and learning in generative models with latent variables.", date(2013, 12, 20), ["stat.ML", "cs.LG"]),
    ("2106.09685v2", "LoRA: Low-Rank Adaptation of Large Language Models",
     ["Edward J. Hu", "Yelong Shen", "Phillip Wallis", "Zeyuan Allen-Zhu"],
     "Fine-tuning large language models efficiently by training small low-rank adapter matrices.", date(2021, 6, 17), ["cs.CL", "cs.LG"]),
    ("1505.04597v1", "U-Net: Convolutional Networks for Biomedical Image Segmentation",
     ["Olaf Ronneberger", "Philipp Fischer", "Thomas Brox"],
     "An encoder-decoder convolutional network for biomedical image segmentation.", date(2015, 5, 18), ["cs.CV"]),
    ("1609.02907v4", "Semi-Supervised Classification with Graph Convolutional Networks", ["Thomas N. Kipf", "Max Welling"],
     "Graph convolutional networks for semi-supervised node classification on graphs.", date(2016, 9, 9), ["cs.LG", "stat.ML"]),
    ("1312.5602v1", "Playing Atari with Deep Reinforcement Learning", ["Volodymyr Mnih", "Koray Kavukcuoglu", "David Silver"],
     "Deep Q-learning agents learn to play Atari games directly from pixels with reinforcement learning.", date(2013, 12, 19), ["cs.LG"]),
    ("2201.11903v6", "Chain-of-Thought Prompting Elicits Reasoning in Large Language Models",
     ["Jason Wei", "Xuezhi Wang", "Dale Schuurmans", "Maarten Bosma"],
     "Prompting language models with intermediate reasoning steps improves multi-step reasoning.", date(2022, 1, 28), ["cs.CL", "cs.AI"]),
    ("1502.03167v3", "Batch Normalization: Accelerating Deep Network Training by Reducing Internal Covariate Shift",
     ["Sergey Ioffe", "Christian Szegedy"],
     "Normalizing layer inputs per mini-batch to speed up deep neural network training.", date(2015, 2, 11), ["cs.LG"]),
    ("2006.11239v2", "Denoising Diffusion Probabilistic Models", ["Jonathan Ho", "Ajay Jain", "Pieter Abbeel"],
     "Diffusion models generate high-quality images by learning to reverse a noising process.", date(2020, 6, 19), ["cs.LG", "stat.ML"]),
    ("1301.3781v3", "Efficient Estimation of Word Representations in Vector Space",
     ["Tomas Mikolov", "Kai Chen", "Greg Corrado", "Jeffrey Dean"],
     "Word2vec: learning word embeddings from large text corpora efficiently.", date(2013, 1, 16), ["cs.CL"]),
    ("1506.02640v5", "You Only Look Once: Unified, Real-Time Object Detection",
     ["Joseph Redmon", "Santosh Divvala", "Ross Girshick", "Ali Farhadi"],
     "YOLO: real-time object detection as a single regression problem.", date(2015, 6, 8), ["cs.CV"]),
    ("2103.00020v1", "Learning Transferable Visual Models From Natural Language Supervision",
     ["Alec Radford", "Jong Wook Kim", "Chris Hallacy", "Aditya Ramesh"],
     "CLIP: learning image representations from natural language supervision with image-text pairs.", date(2021, 2, 26), ["cs.CV", "cs.LG"]),
    ("1907.11692v1", "RoBERTa: A Robustly Optimized BERT Pretraining Approach",
     ["Yinhan Liu", "Myle Ott", "Naman Goyal", "Jingfei Du"],
     "A careful replication of BERT pre-training with better training choices for language understanding.", date(2019, 7, 26), ["cs.CL"]),
    ("2302.13971v1", "LLaMA: Open and Efficient Foundation Language Models",
     ["Hugo Touvron", "Thibaut Lavril", "Gautier Izacard", "Xavier Martinet"],
     "A family of open foundation large language models trained on public data.", date(2023, 2, 27), ["cs.CL"]),
    ("2312.00752v2", "Mamba: Linear-Time Sequence Modeling with Selective State Spaces", ["Albert Gu", "Tri Dao"],
     "Selective state space models as a linear-time alternative to transformer attention.", date(2023, 12, 1), ["cs.LG", "cs.AI"]),
    ("1910.10683v4", "Exploring the Limits of Transfer Learning with a Unified Text-to-Text Transformer",
     ["Colin Raffel", "Noam Shazeer", "Adam Roberts", "Katherine Lee"],
     "T5: casting every language task as text-to-text with a transformer and transfer learning.", date(2019, 10, 23), ["cs.LG", "cs.CL"]),
    ("2001.08361v1", "Scaling Laws for Neural Language Models", ["Jared Kaplan", "Sam McCandlish", "Tom Henighan"],
     "Language model loss follows power laws in model size, data and compute.", date(2020, 1, 23), ["cs.LG", "stat.ML"]),
    ("1409.0473v7", "Neural Machine Translation by Jointly Learning to Align and Translate",
     ["Dzmitry Bahdanau", "Kyunghyun Cho", "Yoshua Bengio"],
     "An attention mechanism for neural machine translation that learns soft alignments.", date(2014, 9, 1), ["cs.CL", "cs.LG"]),
    ("1602.03837v1", "Observation of Gravitational Waves from a Binary Black Hole Merger",
     ["LIGO Scientific Collaboration", "Virgo Collaboration"],
     "First direct detection of gravitational waves, from two merging black holes.", date(2016, 2, 11), ["gr-qc", "astro-ph.HE"]),
    ("1207.7214v2", "Observation of a new particle in the search for the Standard Model Higgs boson with the ATLAS detector at the LHC",
     ["ATLAS Collaboration"],
     "Discovery of a new boson consistent with the Standard Model Higgs boson in proton collisions.", date(2012, 7, 31), ["hep-ex"]),
]


def _papers() -> list[ArxivPaper]:
    return [ArxivPaper(i, t, list(a), d, p, list(c)) for i, t, a, d, p, c in _CATALOG]


def _base(arxiv_id: str) -> str:
    return re.sub(r"v\d+$", "", arxiv_id)


class OfflineSource:
    name = "Offline catalog"

    def search(self, query: SearchQuery, start: int, max_results: int) -> list[ArxivPaper]:
        scorer = RelevanceScorer()
        matches = []
        for paper in _papers():
            text = f"{paper.title} {paper.abstract}".lower()
            if query.categories and not set(query.categories) & set(paper.categories):
                continue
            if query.keywords and not any(k.lower() in text or set(words(k)) <= set(words(text))
                                          for k in query.keywords):
                continue
            if query.title:
                if query.exact_title and query.title.lower() not in paper.title.lower():
                    continue
                if not query.exact_title and not set(words(query.title)) & set(words(paper.title)):
                    continue
            matches.append(paper)
        matches.sort(key=lambda p: (-scorer.score(p, query)[0], p.title))
        return matches[start:start + max_results]

    def get_by_ids(self, ids: list[str]) -> list[ArxivPaper]:
        wanted = {_base(i) for i in ids}
        return [p for p in _papers() if p.base_id in wanted]

    def find_by_title(self, title: str) -> ArxivPaper | None:
        best = max(_papers(), key=lambda p: title_similarity(p.title, title))
        return best if title_similarity(best.title, title) >= 0.5 else None


SAMPLE_REFERENCES = """\
[1] A. Vaswani, N. Shazeer, N. Parmar, et al., "Attention is all you need," in Advances in Neural Information Processing Systems, 2017.
[2] Devlin, J., Chang, M.-W., Lee, K., & Toutanova, K. (2018). BERT: Pre-training of deep bidirectional transformers for language understanding. arXiv preprint arXiv:1810.04805.
[3] K. He, X. Zhang, S. Ren, and J. Sun, "Deep residual learning for image recognition," in CVPR, 2016.
[4] D. P. Kingma and J. Ba. Adam: A method for stochastic optimization. arXiv:1412.6980, 2014.
[5] J. Smith, "A study of soil moisture sensors in tropical agriculture," Journal of Agri Tech, 2019.
"""

# Five of Prof. Loke Kar Seng's most-cited first-author papers (Google Scholar profile "Loke KS"), IEEE style.
# They were published at IEEE/conference venues, not on arXiv, so they also demo the "not found" path.
LOKE_REFERENCES = """\
[1] K. S. Loke, "Impact of financial ratios and technical analysis on stock price prediction using random forests," in 2017 International Conference on Computer and Drone Applications (IConDA), 2017, pp. 38-42.
[2] K. S. Loke and O. C. Ann, "Food traceability and prevention of location fraud using blockchain," in 2020 IEEE 8th R10 Humanitarian Technology Conference (R10-HTC), 2020, pp. 1-5.
[3] K. S. Loke and M. Cheong, "Efficient textile recognition via decomposition of co-occurrence matrices," in 2009 IEEE International Conference on Signal and Image Processing Applications, 2009.
[4] K. S. Loke, "Automatic recognition of clothes pattern and motifs empowering online fashion shopping," in 2017 IEEE International Conference on Consumer Electronics-Taiwan (ICCE-TW), 2017.
[5] K. S. Loke, "Texture recognition using a novel input layer for deep convolutional neural network," in 2018 IEEE 3rd International Conference on Communication and Information Systems (ICCIS), 2018.
"""
