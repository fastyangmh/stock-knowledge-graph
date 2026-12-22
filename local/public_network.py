"""Build the public company network from verified, private snapshots."""
from collections import defaultdict
from statistics import correlation, StatisticsError

from .network_schema import REVISION, validate_network, topics
from .semantic import cosine, normalized


def rank_companies(groups, moves, documents, vectors):
    """Same-industry peers by code, and by signed Pearson r on complete common dates."""
    peers = defaultdict(list)
    for code in sorted(groups):
        peers[groups[code]].append(code)
    varying = {code for code, series in moves.items() if len(series) >= 5 and len(set(series)) > 1}
    result = {}
    for code, sector in groups.items():
        others = [peer for peer in peers[sector] if peer != code]
        prices = []
        for peer in others:
            if code not in varying or peer not in varying or len(moves[code]) != len(moves[peer]):
                continue
            try:
                r = correlation(moves[code], moves[peer])
            except StatisticsError:
                continue  # Zero variance.
            prices.append([peer, r])
        prices.sort(key=lambda item: (-item[1], item[0]))
        result[code] = dict(industry=others[:3], price=[[p, round(r, 5)] for p, r in prices[:3]], semantic=[])
    if len(documents) != len(vectors):
        raise ValueError('missing announcement vectors')
    unit = [normalized(row) for row in vectors]
    labels = [topics(doc['title']) for doc in documents]
    best = defaultdict(dict)
    for i, doc in enumerate(documents):
        a = doc['code']
        for j in range(i):
            b = documents[j]['code']
            common = labels[i] & labels[j]
            if a == b or not common:
                continue
            score = cosine(unit[i], unit[j])
            if score >= .75 and (b not in best[a] or score > best[a][b][0]):
                best[a][b] = (score, i, j, min(common))
                best[b][a] = (score, j, i, min(common))
    for code, matches in best.items():
        ranked = sorted(matches.items(), key=lambda item: (-item[1][0], item[0]))
        result[code]['semantic'] = [[peer, round(score, 5), i, j, topic]
                                    for peer, (score, i, j, topic) in ranked[:3]]
    return result


def build_network(companies, documents, samples, as_of, quarter, month, encode):
    days = sorted(samples)
    moves = {code: [samples[day][code] for day in days] for code in companies
             if all(code in samples[day] for day in days)}
    vectors = encode([doc['title'] for doc in documents]) if documents else []
    ranked = rank_companies({k: v['sector'] for k, v in companies.items()}, moves, documents, vectors)
    net = dict(as_of=as_of, quarter=quarter, month=month, days=days, model=REVISION,
               companies={code: dict(row, **ranked[code]) for code, row in companies.items()},
               documents=documents)
    validate_network(net)
    return net
