#!/usr/bin/env python3
"""영어 히든 워드(#wordsim-en)가 읽는 data/wordsim-en/ 자료를 만듭니다.

유사도 계산은 한국어 히든 워드(scripts/build-wordsim-data.py)와 같습니다. 두 단어를 세 기준으로 재서 합칩니다.
  ① 의미적 거리   두 단어의 사전 뜻풀이가 얼마나 겹치는지
                  WordNet 영어 사전의 뜻풀이를 문장 임베딩 모델(all-mpnet-base-v2)로 비교
                  https://wordnet.princeton.edu/  (WordNet 3.0 License)
  ② 문맥적 공생   fastText 영어 단어 벡터(cc.en.300)
                  https://fasttext.cc/docs/en/crawl-vectors.html  (CC BY-SA 3.0)
  ③ 관계적 구조   ConceptNet Numberbatch 영어 벡터
                  https://github.com/commonsense/conceptnet-numberbatch  (CC BY-SA 4.0)
합치는 방식(표준 점수 평균, 빠진 기준 채우기, -1~1 눈금)도 한국어 스크립트의 combine() 을 그대로 씁니다.

만드는 파일 (형식은 data/wordsim/ 과 같음)
  data/wordsim-en/vocab.txt   추측할 수 있는 단어 (소문자 기본형, 자주 쓰이는 순)
  data/wordsim-en/meta.json   첫 문제 날짜, 오늘의 단어 수, 추가 게임 문제 수
  data/wordsim-en/p/NNN.bin   오늘의 단어 NNN번
  data/wordsim-en/f/NNN.bin   추가 게임 문제 NNN번

쓰는 법
  curl -O https://dl.fbaipublicfiles.com/fasttext/vectors-crawl/cc.en.300.vec.gz
  curl -O https://conceptnet.s3.amazonaws.com/downloads/2019/numberbatch/numberbatch-19.08.txt.gz
  pip install numpy kiwipiepy sentence-transformers nltk
  python3 -c "import nltk; nltk.download('wordnet')"
  python3 scripts/build-wordsim-en-data.py cc.en.300.vec.gz numberbatch-19.08.txt.gz [--show]

HIDDEN·FREE 에 단어를 더할 때는 맨 뒤에 붙이세요(이미 나간 문제 순서가 바뀌지 않음).
"""
import gzip
import importlib.util
import json
import os
import random
import re
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'data', 'wordsim-en')
START = '2026-11-29'
VOCAB_SIZE = 30000
MAX_LINES = 400000
SEED = 20261129
FIRST_BATCH = 140   # 바꾸지 마세요 (처음 섞은 오늘의 단어 수)
FREE_BATCH = 130    # 바꾸지 마세요 (처음 섞은 추가 게임 단어 수)

# 한국어 스크립트의 합치는 방식을 그대로 가져옵니다.
_spec = importlib.util.spec_from_file_location('wsko', os.path.join(ROOT, 'scripts', 'build-wordsim-data.py'))
ko = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ko)

# 오늘의 단어 후보: 누구나 아는 일반 명사
HIDDEN = '''
apple ocean train umbrella coffee school hospital winter music friend cat dog bicycle library refrigerator
summer sky cloud wind rainbow calendar clock glasses mirror chair desk pencil eraser bag
shoe hat glove scarf sock skirt pants shirt bed pillow blanket window roof stairs elevator
airport airplane bus subway taxi harbor bridge tunnel highway bank market restaurant bakery
soup noodle rice chicken pizza cake chocolate milk tea beer wine watermelon strawberry
grape banana potato carrot onion garlic salt sugar tree sunflower garden lighthouse waterfall
lake cave desert volcano earthquake storm snowman christmas birthday wedding graduation travel vacation festival
soccer baseball basketball swimming hiking fishing cooking painting photograph movie novel song ballet piano guitar
teacher doctor police firefighter chef singer actor writer painter farmer president grandmother baby family neighbor
moon star planet rocket castle island forest river mountain beach candle key lamp
'''.split()

# 추가 게임 후보: HIDDEN 과 겹치지 않게
FREE = '''
rabbit tiger lion elephant giraffe monkey penguin whale shark dolphin turtle frog butterfly ant spider
eagle sparrow pigeon duck pig goat fox wolf squirrel chick rose tulip pine maple grass
mushroom cactus field wave sand rock ice sun universe earth thunder lightning fog computer phone
television camera radio keyboard robot spoon chopsticks plate pot kettle hammer scissors lock
bulb dumpling sandwich salad steak candy cookie cheese butter egg peach lemon cherry tomato cucumber
cabbage juice car truck submarine helicopter playground park museum theater hotel church classroom
exam homework letter stamp newspaper magazine love happiness hope princess pirate wizard soldier nurse lawyer
journalist scientist astronaut tennis golf volleyball boxing marathon olympics violin trumpet drum cartoon puzzle
map compass jewel diamond perfume toothbrush soap towel picnic camping dragon ghost treasure crown sword
'''.split()

WORD = re.compile(r'^[a-z]{2,}$')


def load_fasttext(path, wn):
    lemmas = {l for l in wn.all_lemma_names() if WORD.match(l)}
    words, vecs = [], []
    must = set(HIDDEN) | set(FREE)
    with gzip.open(path, 'rt', encoding='utf-8') as f:
        f.readline()
        for i, line in enumerate(f):
            if i >= MAX_LINES:
                break
            w, rest = line.split(' ', 1)
            if not WORD.match(w) or w not in lemmas:
                continue
            # 기본형만 받습니다 (apples → apple, ran → run 처럼 바뀌는 말은 뺌)
            if not any(wn.morphy(w, pos) == w for pos in ('n', 'v', 'a')) and w not in must:
                continue
            if len(words) >= VOCAB_SIZE and w not in must:
                continue
            words.append(w)
            vecs.append(np.array(rest.split(), dtype=np.float32))
            if len(words) >= VOCAB_SIZE and must <= set(words):
                break
    return words, ko.unit(np.vstack(vecs))


def load_glosses(wn, words):
    texts = []
    for w in words:
        defs = []
        for s in wn.synsets(w)[:6]:
            d = s.definition()
            if d not in defs:
                defs.append(d)
        texts.append('; '.join(defs))
    ids = [i for i, t in enumerate(texts) if t]
    from sentence_transformers import SentenceTransformer
    import torch
    device = 'mps' if torch.backends.mps.is_available() else 'cpu'
    model = SentenceTransformer(ko.ST_MODEL, device=device)
    emb = model.encode([texts[i] for i in ids], batch_size=128, normalize_embeddings=True, show_progress_bar=False)
    m = np.zeros((len(words), emb.shape[1]), dtype=np.float32)
    m[ids] = emb
    have = np.zeros(len(words), dtype=bool)
    have[ids] = True
    return m, have


def write(path, a, comps, ft_scale):
    q = np.clip(np.rint(ko.combine(a, comps, ft_scale) * 10000), -32767, 9999).astype('<i2')
    q[a] = 10000
    q.tofile(path)
    return q


def main():
    args = [x for x in sys.argv[1:] if x != '--show']
    show = '--show' in sys.argv
    if len(args) != 2:
        sys.exit(__doc__)
    from nltk.corpus import wordnet as wn
    words, ft = load_fasttext(args[0], wn)
    index = {w: i for i, w in enumerate(words)}
    dup = {w for w in HIDDEN + FREE if (HIDDEN + FREE).count(w) > 1}
    if dup:
        sys.exit('HIDDEN·FREE 에 중복된 단어: ' + ' '.join(sorted(dup)))
    missing = [w for w in HIDDEN if w not in index]
    if missing:
        sys.exit('단어 목록에 없는 오늘의 단어 후보: ' + ' '.join(missing))
    print(f'② 문맥적 공생: {len(words):,}개')
    nb, nb_have = ko.load_numberbatch(args[1], index, 'en')
    print(f'③ 관계적 구조: {nb_have.sum():,}개 ({nb_have.mean():.0%})')
    df, df_have = load_glosses(wn, words)
    print(f'① 의미적 거리: {df_have.sum():,}개 ({df_have.mean():.0%})')
    comps = {'def': (df, df_have), 'ctx': (ft, np.ones(len(words), dtype=bool)), 'rel': (nb, nb_have)}

    order = HIDDEN[:FIRST_BATCH]
    random.Random(SEED).shuffle(order)
    order += HIDDEN[FIRST_BATCH:]
    free = FREE[:FREE_BATCH]
    random.Random(SEED + 1).shuffle(free)
    free = [w for w in free + FREE[FREE_BATCH:] if w in index]
    skipped = [w for w in FREE if w not in index]
    if skipped:
        print('추가 게임에서 건너뛴 단어: ' + ' '.join(skipped))

    sample = ft @ ft[[index[w] for w in order]].T
    ft_scale = (float(sample.mean()), float(sample.std()))

    for sub in ('p', 'f'):
        os.makedirs(os.path.join(OUT, sub), exist_ok=True)
    with open(os.path.join(OUT, 'vocab.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(words) + '\n')
    for sub, lst in (('p', order), ('f', free)):
        for n, w in enumerate(lst):
            q = write(os.path.join(OUT, sub, f'{n:03d}.bin'), index[w], comps, ft_scale)
            if show and (sub == 'p' and n < 12 or sub == 'f' and n < 4):
                top = np.argsort(-q)[1:13]
                print(f'{sub}{n:03d} {w}: ' + ' '.join(f'{words[i]}({q[i] / 100:.0f})' for i in top))
    with open(os.path.join(OUT, 'meta.json'), 'w', encoding='utf-8') as f:
        json.dump({'start': START, 'count': len(order), 'free': len(free), 'vocab': len(words)}, f)
    print(f'단어 {len(words):,}개, 오늘의 단어 {len(order)}개, 추가 게임 {len(free)}개 → {OUT}')


if __name__ == '__main__':
    main()
