#!/usr/bin/env python3
"""히든 워드 게임(#wordsim)이 읽는 data/wordsim/ 자료를 만듭니다.

유사도는 한 가지 벡터의 코사인 유사도가 아니라, 두 단어를 세 기준으로 따로 재서 합친 값입니다.
  ① 의미적 거리   두 단어의 사전 뜻풀이가 얼마나 겹치는지
                  위키낱말사전(Wiktionary) 한국어 표제어의 뜻풀이를 문장 임베딩 모델로 비교합니다.
                  https://kaikki.org/dictionary/Korean/  (CC BY-SA 4.0)
                  모델 sentence-transformers/all-mpnet-base-v2 (Apache-2.0)
  ② 문맥적 공생   두 단어가 같은 문장·비슷한 맥락에 얼마나 자주 함께 나오는지
                  웹 문서와 위키백과로 학습한 fastText 한국어 단어 벡터(cc.ko.300)
                  https://fasttext.cc/docs/en/crawl-vectors.html  (CC BY-SA 3.0)
  ③ 관계적 구조   두 단어가 '~의 일종', '~의 부분', '~에 쓰임', '반의어' 같은 관계로 어떻게 이어지는지
                  ConceptNet 지식 그래프의 관계를 담은 Numberbatch 벡터
                  https://github.com/commonsense/conceptnet-numberbatch  (CC BY-SA 4.0)

기준마다 정답과 모든 단어의 유사도를 구해 표준 점수(z)로 바꾸고 WEIGHTS 비율로 평균합니다.
어떤 기준에 자료가 없는 단어는 나머지 기준 평균의 절반으로 채웁니다(자료가 적은 단어가 튀지 않도록).
합친 점수는 -1~1 범위의 익숙한 유사도 눈금으로 옮겨 저장합니다.

만드는 파일
  data/wordsim/vocab.txt     추측할 수 있는 단어 목록 (한 줄에 한 단어, 자주 쓰이는 순)
  data/wordsim/meta.json     첫 문제 날짜, 문제 수
  data/wordsim/f/NNN.bin     추가 게임 문제 NNN번 (형식은 p/ 와 같음)
  data/wordsim/p/NNN.bin     문제 NNN번의 정답과 vocab.txt 모든 단어의 유사도
                             (Int16 little-endian, 유사도 × 10000, vocab.txt 순서, 정답은 10000)

쓰는 법 (자료 약 3GB를 한 번 내려받아야 합니다)
  curl -O https://dl.fbaipublicfiles.com/fasttext/vectors-crawl/cc.ko.300.vec.gz
  curl -O https://conceptnet.s3.amazonaws.com/downloads/2019/numberbatch/numberbatch-19.08.txt.gz
  curl -O https://kaikki.org/dictionary/Korean/kaikki.org-dictionary-Korean.jsonl
  pip install numpy kiwipiepy sentence-transformers
  python3 scripts/build-wordsim-data.py cc.ko.300.vec.gz numberbatch-19.08.txt.gz kaikki.org-dictionary-Korean.jsonl
  (맨 뒤에 --show 를 붙이면 문제마다 가장 가까운 단어를 보여 줍니다)

문제는 START 날짜(한국 시간)부터 하루에 하나씩 HIDDEN 순서를 섞어 냅니다.
문제를 다 쓰면 처음 문제로 돌아가니, 그 전에 HIDDEN 에 단어를 더 넣고 다시 만들어 커밋하세요.
이미 지난 문제의 순서가 바뀌지 않도록 새 단어는 HIDDEN 맨 뒤에 붙입니다(앞쪽 순서는 그대로 유지됨).
"""
import gzip
import json
import os
import random
import re
import sys

import numpy as np
from kiwipiepy import Kiwi

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'data', 'wordsim')
START = '2026-11-25'
VOCAB_SIZE = 40000      # 추측할 수 있는 단어 수 (자주 쓰이는 순)
MAX_LINES = 300000      # 벡터 파일에서 읽을 최대 줄 수 (파일은 빈도순)
SEED = 20261125
FIRST_BATCH = 135   # 바꾸지 마세요 (처음 섞은 단어 수)
# 세 기준의 비율 (의미적 거리, 문맥적 공생, 관계적 구조)
WEIGHTS = {'def': 1 / 3, 'ctx': 1 / 3, 'rel': 1 / 3}
MISSING = 0.5       # 자료가 없는 기준은 다른 기준 평균의 이 비율로 채웁니다
ST_MODEL = 'sentence-transformers/all-mpnet-base-v2'

# 정답 후보: 누구나 아는 일반 명사. 새 단어는 맨 뒤에 붙이세요.
HIDDEN = '''
사과 바다 기차 우산 커피 학교 병원 겨울 음악 친구 고양이 강아지 자전거 도서관 냉장고
여름 하늘 구름 바람 무지개 별빛 달력 시계 안경 거울 의자 책상 연필 지우개 가방
신발 모자 장갑 목도리 양말 치마 바지 셔츠 침대 베개 이불 창문 지붕 계단 엘리베이터
공항 비행기 버스 지하철 택시 항구 다리 터널 고속도로 신호등 우체국 은행 시장 식당 빵집
김치 라면 떡볶이 비빔밥 치킨 피자 케이크 초콜릿 아이스크림 우유 녹차 맥주 와인 수박 딸기
포도 바나나 감자 고구마 당근 양파 마늘 소금 설탕 간장 나무 해바라기 정원 등대 폭포
호수 동굴 사막 화산 지진 태풍 눈사람 크리스마스 생일 결혼 졸업 여행 휴가 축제 운동
축구 야구 농구 수영 등산 낚시 요리 그림 사진 영화 소설 노래 발레 피아노 기타
선생님 의사 경찰 소방관 요리사 가수 배우 작가 화가 농부 대통령 할머니 아기 가족 이웃
'''.split()

# 추가 게임('새 단어로 한 판 더') 정답 후보. 오늘의 단어(HIDDEN)와 겹치지 않게 따로 둡니다.
# 새 단어는 맨 뒤에 붙이세요. 단어 목록에 없는 말은 건너뜁니다.
FREE_BATCH = 150    # 바꾸지 마세요 (처음 섞은 단어 수)
FREE = '''
토끼 호랑이 사자 코끼리 기린 원숭이 펭귄 고래 상어 돌고래 거북 개구리 나비 개미 거미
독수리 참새 비둘기 오리 돼지 염소 여우 늑대 다람쥐 병아리 장미 튤립 벚꽃 소나무 단풍
잔디 버섯 선인장 숲 들판 해변 파도 모래 바위 얼음 태양 우주 지구 행성 로켓
번개 천둥 안개 컴퓨터 휴대폰 텔레비전 카메라 라디오 키보드 로봇 숟가락 젓가락 접시 냄비 주전자
망치 가위 열쇠 자물쇠 촛불 전구 국수 만두 김밥 불고기 삼겹살 햄버거 샌드위치 샐러드 스테이크
사탕 과자 쿠키 치즈 버터 계란 복숭아 레몬 체리 토마토 오이 배추 주스 콜라 소주
자동차 트럭 잠수함 헬리콥터 놀이터 공원 박물관 미술관 극장 호텔 교회 경찰서 대학교 교실 운동장
시험 숙제 방학 지갑 편지 우표 신문 잡지 사랑 행복 희망 공주 해적 마법사 군인
간호사 변호사 기자 과학자 우주인 테니스 골프 배구 탁구 권투 마라톤 올림픽 바이올린 트럼펫 드럼
만화 퍼즐 설날 추석 지도 나침반 보석 다이아몬드 향수 칫솔 비누 수건 냉면 소풍 캠핑
'''.split()


HANGUL = re.compile(r'^[가-힣]+$')


def unit(m):
    n = np.linalg.norm(m, axis=1, keepdims=True)
    n[n == 0] = 1
    return (m / n).astype(np.float32)


def load_fasttext(path):
    """② 문맥적 공생. 추측할 수 있는 단어 목록도 여기서 정합니다."""
    kiwi = Kiwi()
    words, vecs = [], []
    hidden = set(HIDDEN)
    with gzip.open(path, 'rt', encoding='utf-8') as f:
        f.readline()
        for i, line in enumerate(f):
            if i >= MAX_LINES:
                break
            w, rest = line.split(' ', 1)
            if not HANGUL.match(w):
                continue
            t = kiwi.tokenize(w)
            # 명사(일반·고유) 한 덩어리이거나, '-다'로 끝나는 동사·형용사 기본형만 받습니다.
            # ('사과를', '먹었다'처럼 조사·어미가 붙은 말은 뺍니다.)
            noun = len(t) == 1 and t[0].tag in ('NNG', 'NNP') and t[0].form == w
            verb = (len(t) == 2 and t[0].tag.split('-')[0] in ('VV', 'VA')
                    and t[1].form == '다' and w.endswith('다'))
            if not (noun or verb or w in hidden):
                continue
            if len(words) >= VOCAB_SIZE and w not in hidden:
                continue
            words.append(w)
            vecs.append(np.array(rest.split(), dtype=np.float32))
            if len(words) >= VOCAB_SIZE and hidden <= set(words):
                break
    return words, unit(np.vstack(vecs))


def load_numberbatch(path, index, lang='ko'):
    """③ 관계적 구조. 반환: (행렬, 자료가 있는 단어 표시)"""
    m = None
    have = np.zeros(len(index), dtype=bool)
    with gzip.open(path, 'rt', encoding='utf-8') as f:
        dim = int(f.readline().split()[1])
        m = np.zeros((len(index), dim), dtype=np.float32)
        for line in f:
            if not line.startswith(f'/c/{lang}/'):
                continue
            key, rest = line.split(' ', 1)
            i = index.get(key[len(lang) + 4:])
            if i is not None:
                m[i] = np.array(rest.split(), dtype=np.float32)
                have[i] = True
    return unit(m), have


def load_glosses(path, index):
    """① 의미적 거리. 단어마다 위키낱말사전 뜻풀이를 모아 문장 임베딩으로 바꿉니다."""
    texts = {}
    with open(path, encoding='utf-8') as f:
        for line in f:
            e = json.loads(line)
            i = index.get(e.get('word', ''))
            if i is None:
                continue
            for s in e.get('senses', []):
                # '~의 다른 표기', '~의 한자' 같은 형태 안내는 뜻이 아니라서 뺍니다.
                if 'form_of' in s or 'alt_of' in s or 'no-gloss' in s.get('tags', []):
                    continue
                for g in s.get('glosses', [])[-1:]:
                    g = g.strip()
                    if g and g not in texts.setdefault(i, []):
                        texts[i].append(g)
    ids = sorted(i for i, t in texts.items() if t)
    from sentence_transformers import SentenceTransformer
    import torch
    device = 'mps' if torch.backends.mps.is_available() else 'cpu'
    model = SentenceTransformer(ST_MODEL, device=device)
    emb = model.encode(['; '.join(texts[i][:6]) for i in ids], batch_size=128,
                       normalize_embeddings=True, show_progress_bar=True)
    m = np.zeros((len(index), emb.shape[1]), dtype=np.float32)
    m[ids] = emb
    have = np.zeros(len(index), dtype=bool)
    have[ids] = True
    return m, have, texts


def zscore(s, have):
    v = s[have]
    return (s - v.mean()) / (v.std() + 1e-9)


def combine(a, comps, ft_scale):
    """정답 a에 대한 모든 단어의 최종 유사도(-1~1)."""
    n = len(next(iter(comps.values()))[0])
    num = np.zeros(n, dtype=np.float64)
    den = np.zeros(n, dtype=np.float64)
    zs = {}
    for k, (m, have) in comps.items():
        if not have[a]:
            continue          # 정답에 이 기준의 자료가 없으면 이번 문제에선 뺍니다
        z = zscore(m @ m[a], have)
        zs[k] = (z, have)
        num += WEIGHTS[k] * np.where(have, z, 0)
        den += WEIGHTS[k] * have
    avail = num / np.maximum(den, 1e-9)
    total = sum(WEIGHTS[k] for k in zs)
    filled = num + (total - den) * MISSING * avail
    comb = filled / total
    comb = (comb - comb.mean()) / comb.std()
    mean, std = ft_scale
    out = mean + comb * std
    # 위쪽은 부드럽게 눌러 정답(1.0) 말고는 0.95를 넘지 않게 합니다(순서는 그대로).
    hi = out > 0.5
    out[hi] = 0.5 + 0.45 * np.tanh((out[hi] - 0.5) / 0.45)
    out = np.clip(out, -0.95, 0.95)
    out[a] = 1.0
    return out


def main():
    args = [x for x in sys.argv[1:] if x != '--show']
    show = '--show' in sys.argv
    if len(args) != 3:
        sys.exit(__doc__)
    words, ft = load_fasttext(args[0])
    index = {w: i for i, w in enumerate(words)}
    missing = [w for w in HIDDEN if w not in index]
    if missing:
        sys.exit('벡터 파일에 없는 정답 후보: ' + ' '.join(missing))
    dup = {w for w in HIDDEN if HIDDEN.count(w) > 1}
    if dup:
        sys.exit('HIDDEN 에 중복된 단어: ' + ' '.join(sorted(dup)))
    # 처음 FREE_BATCH 개만 한 번 섞고, 뒤에 붙인 단어는 그 순서대로 이어 붙입니다.
    free = FREE[:FREE_BATCH]
    random.Random(SEED + 1).shuffle(free)
    free = [w for w in dict.fromkeys(free + FREE[FREE_BATCH:]) if w in index and w not in HIDDEN]
    skipped = [w for w in FREE if w not in free]
    if skipped:
        print('추가 게임에서 건너뛴 단어: ' + ' '.join(skipped))
    print(f'② 문맥적 공생: {len(words):,}개')
    nb, nb_have = load_numberbatch(args[1], index)
    print(f'③ 관계적 구조: {nb_have.sum():,}개 ({nb_have.mean():.0%})')
    df, df_have, _ = load_glosses(args[2], index)
    print(f'① 의미적 거리: {df_have.sum():,}개 ({df_have.mean():.0%})')
    comps = {'def': (df, df_have), 'ctx': (ft, np.ones(len(words), dtype=bool)), 'rel': (nb, nb_have)}

    # 처음 만든 목록(앞 FIRST_BATCH 개)만 한 번 섞고, 뒤에 붙인 단어는 그 순서대로 이어 붙입니다.
    # 그래서 단어를 더해도 이미 나간 문제의 순서는 바뀌지 않습니다.
    order = HIDDEN[:FIRST_BATCH]
    random.Random(SEED).shuffle(order)
    order += HIDDEN[FIRST_BATCH:]

    # 최종 점수 눈금: fastText 유사도의 평균·표준편차(예전과 비슷한 숫자로 보이도록)
    sample = ft @ ft[[index[w] for w in order]].T
    ft_scale = (float(sample.mean()), float(sample.std()))

    os.makedirs(os.path.join(OUT, 'p'), exist_ok=True)
    with open(os.path.join(OUT, 'vocab.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(words) + '\n')
    for n, w in enumerate(order):
        a = index[w]
        sims = combine(a, comps, ft_scale)
        q = np.clip(np.rint(sims * 10000), -32767, 9999).astype('<i2')
        q[a] = 10000
        q.tofile(os.path.join(OUT, 'p', f'{n:03d}.bin'))
        if show:
            top = np.argsort(-q)[1:16]
            print(f'{n:03d} {w}: ' + ' '.join(f'{words[i]}({q[i] / 100:.0f})' for i in top))
    # 추가 게임 문제: f/NNN.bin (형식은 p/ 와 같음)
    os.makedirs(os.path.join(OUT, 'f'), exist_ok=True)
    for n, w in enumerate(free):
        a = index[w]
        q = np.clip(np.rint(combine(a, comps, ft_scale) * 10000), -32767, 9999).astype('<i2')
        q[a] = 10000
        q.tofile(os.path.join(OUT, 'f', f'{n:03d}.bin'))
    with open(os.path.join(OUT, 'meta.json'), 'w', encoding='utf-8') as f:
        json.dump({'start': START, 'count': len(order), 'free': len(free), 'vocab': len(words)}, f)
    print(f'단어 {len(words):,}개, 오늘의 단어 {len(order)}개, 추가 게임 {len(free)}개 → {OUT}')


if __name__ == '__main__':
    main()
