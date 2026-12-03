"""Build the RDF graph, run the SPARQL queries and export their result views."""

import csv
import json
import re
from pathlib import Path
from urllib.parse import quote

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import DCTERMS, OWL, RDF, RDFS, XSD

from report_ui import render_result
from route_analysis import route_ranker, write_validation

ROOT = Path(__file__).resolve().parent
KG = Namespace("https://w3id.org/beijing-metro-course/schema/")
ID = Namespace("https://w3id.org/beijing-metro-course/id/")
METRO = URIRef("https://maps.gaode.com/ssr/subway/beijing-1100")
T1_SOURCE = URIRef("https://www.mtr.bj.cn/service/line/distable/Yizhuang%20T1%20Line.html")
SOURCES = {
    "metro-tour": URIRef("https://japanese.beijing.gov.cn/specials/beijinglifeonthesubway/"),
    "shougang": URIRef("https://english.beijing.gov.cn/specials/greenway2026/mbldwhdk/202606/t20260610_4694455.html"),
    "shougang-east": URIRef("https://www.beijing.gov.cn/fuwu/bmfw/sy/jrts/202509/t20250910_4197917.html"),
    "moshikou": URIRef("https://www.beijing.gov.cn/fuwu/bmfw/sy/jrts/202402/t20240215_3561787.html"),
    "universal": URIRef("https://www.universalbeijingresort.com/zh_CN/ubrbasepage/ruhedaoda"),
    "fragrant": URIRef("https://gygl.beijing.gov.cn/mlgy/mlgy_lsmy/202305/t20230505_3087852.html"),
    "botanical": URIRef("https://gzw.beijing.gov.cn/yggq/qydt/202503/t20250318_4036903.html"),
    "palace": URIRef("https://www.dpm.org.cn/Visit.html"),
    "guide": URIRef("https://focacsummit.mfa.gov.cn/hyfw/201807/t20180712_5860770.htm"),
    "rail-guide": URIRef("https://zdzqgw.beijing.gov.cn/zqfw/cxzn/202310/t20231012_3275952.html"),
}
CLASSES = {
    "Entity": ("领域实体", None),
    "Line": ("地铁线路", "Entity"),
    "Station": ("地铁站", "Entity"),
    "Attraction": ("景点", "Entity"),
    "Museum": ("博物馆", "Attraction"),
    "HeritageSite": ("历史地标", "Attraction"),
    "Park": ("公园", "Attraction"),
    "HistoricStreet": ("历史或商业街区", "Attraction"),
    "CulturalVenue": ("文化场馆", "Attraction"),
}
PROPERTIES = {
    "onLine": ("属于线路", KG.Station, KG.Line),
    "nextTo": ("相邻站", KG.Station, KG.Station),
    "servedBy": ("下车站", KG.Attraction, KG.Station),
}


def build_graph():
    graph = Graph()
    graph.bind("kg", KG)
    graph.bind("id", ID)
    graph.bind("dcterms", DCTERMS)
    graph.add((URIRef(str(KG)), RDF.type, OWL.Ontology))

    for name, (label, parent) in CLASSES.items():
        graph.add((KG[name], RDF.type, OWL.Class))
        graph.add((KG[name], RDFS.label, Literal(label, lang="zh")))
        if parent:
            graph.add((KG[name], RDFS.subClassOf, KG[parent]))

    for name, (label, domain, range_) in PROPERTIES.items():
        graph.add((KG[name], RDF.type, OWL.ObjectProperty))
        graph.add((KG[name], RDFS.label, Literal(label, lang="zh")))
        graph.add((KG[name], RDFS.domain, domain))
        graph.add((KG[name], RDFS.range, range_))
    graph.add((KG.nextTo, RDF.type, OWL.SymmetricProperty))
    graph.add((KG.isLoop, RDF.type, OWL.DatatypeProperty))
    graph.add((KG.isLoop, RDFS.domain, KG.Line))
    graph.add((KG.isLoop, RDFS.range, XSD.boolean))

    stations = {}
    lines = json.loads((ROOT / "data/lines.json").read_text(encoding="utf-8"))
    for number, label, loop, sequence in lines:
        line = ID[f"line-{number}"]
        graph.add((line, RDF.type, KG.Line))
        graph.add((line, RDFS.label, Literal(label, lang="zh")))
        graph.add((line, DCTERMS.source, T1_SOURCE if number == "t1" else METRO))
        graph.add((line, KG.isLoop, Literal(loop)))
        names = sequence.split()
        assert len(names) == len(set(names)), f"重复站点 {label}"
        ordered = []
        for name in names:
            station = stations.setdefault(name, ID[f"station-{quote(name)}"])
            graph.add((station, RDF.type, KG.Station))
            graph.add((station, RDFS.label, Literal(name, lang="zh")))
            graph.add((station, KG.onLine, line))
            ordered.append(station)
        routing = KG[f"next-{number}"]
        graph.add((line, KG.routingPredicate, routing))
        graph.add((KG.routingPredicate, RDF.type, OWL.AnnotationProperty))
        graph.add((routing, RDF.type, OWL.ObjectProperty))
        graph.add((routing, RDFS.subPropertyOf, KG.nextTo))
        one_way = set()
        if number == 'capital-airport':
            one_way = {("三元桥", "3号航站楼"), ("3号航站楼", "2号航站楼"),
                       ("2号航站楼", "三元桥")}
            for start, end in one_way:
                graph.add((stations[start], routing, stations[end]))
            # The airport end has a terminal loop joined at Sanyuanqiao.
            left, right = stations['三元桥'], stations['3号航站楼']
            graph.add((left, KG.nextTo, right))
            graph.add((right, KG.nextTo, left))
        if loop:
            ordered.append(ordered[0])
        terminal_pairs = {frozenset((stations[start], stations[end]))
                          for start, end in one_way}
        for left, right in zip(ordered, ordered[1:]):
            if frozenset((left, right)) not in terminal_pairs:
                graph.add((left, routing, right))
                graph.add((right, routing, left))
            graph.add((left, KG.nextTo, right))
            graph.add((right, KG.nextTo, left))

    seen = {}
    with (ROOT / "data/attractions.tsv").open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            key = row["id"]
            category = row["type"]
            identity = (row["name"], category)
            assert seen.setdefault(key, identity) == identity
            assert CLASSES[category][1] == "Attraction", row
            attraction = ID[f"poi-{key}"]
            graph.add((attraction, RDF.type, KG.Attraction))
            graph.add((attraction, RDF.type, KG[category]))
            graph.add((attraction, RDFS.label, Literal(row["name"], lang="zh")))
            station = stations[row["station"]]
            graph.add((attraction, KG.servedBy, station))
            evidence = ID[f"access-{key}-{quote(row['station'])}"]
            for predicate, value in (
                (RDF.type, RDF.Statement), (RDF.subject, attraction),
                (RDF.predicate, KG.servedBy), (RDF.object, station),
                (DCTERMS.source, SOURCES[row["source"]]),
            ):
                graph.add((evidence, predicate, value))
    return graph


def validate_graph(graph):
    entities = {kind: set(graph.subjects(RDF.type, KG[kind]))
                for kind in ("Station", "Line", "Attraction")}
    assert sum(map(len, entities.values())) == len(set.union(*entities.values()))
    links = {}
    for name, (_, domain, range_) in PROPERTIES.items():
        pairs = set(graph.subject_objects(KG[name]))
        assert all(left in entities[domain.split("/")[-1]]
                   and right in entities[range_.split("/")[-1]]
                   for left, right in pairs)
        if name == "nextTo":
            assert all(left != right and (right, left) in pairs for left, right in pairs)
            assert all(set(graph.objects(left, KG.onLine)) &
                       set(graph.objects(right, KG.onLine)) for left, right in pairs)
            links[name] = len(pairs) // 2
        else:
            links[name] = len(pairs)
    assert sum(map(len, entities.values())) >= 50 and sum(links.values()) >= 100
    for line in entities["Line"]:
        remaining = set(graph.subjects(KG.onLine, line))
        frontier = [remaining.pop()]
        while frontier:
            neighbors = remaining.intersection(graph.objects(frontier.pop(), KG.nextTo))
            remaining.difference_update(neighbors)
            frontier.extend(neighbors)
        assert not remaining, f"线路子图不连通 {line}"
    return {kind: len(items) for kind, items in entities.items()}, links


def main():
    graph = build_graph()
    entities, links = validate_graph(graph)
    graph.serialize(ROOT / "北京地铁知识图谱.rdf", format="pretty-xml")
    reloaded = Graph().parse(ROOT / "北京地铁知识图谱.rdf", format="xml")
    assert set(graph) == set(reloaded)
    output = ROOT / "results"
    output.mkdir(exist_ok=True)

    specs = [
        ("01-line-attractions",
         ("线路", "下车站", "景点")),
        ("02-one-transfer",
         ("起点", "首乘线路", "换乘站", "次乘线路", "下车站", "景点", "总乘车站数", "首段路径", "次段路径")),
    ]
    results = {}
    explorer = {'index': [], 'transfer': []}
    rank = route_ranker(reloaded, KG)
    lines = json.loads((ROOT / 'data/lines.json').read_text(encoding='utf-8'))
    station_order = next(sequence.split() for number, _, _, sequence in lines if number == '1')
    for stem, columns in specs:
        query = (ROOT / f"queries/{stem}.rq").read_text(encoding="utf-8")
        rows = [tuple(map(str, row)) for row in reloaded.query(query)]

        all_query, parameter_count = re.subn(r'^  VALUES .*\n', '', query, count=1, flags=re.M)
        assert parameter_count == 1
        key = 'index' if stem.startswith('01') else 'transfer'
        explorer[key] = [tuple(map(str, row)) for row in reloaded.query(all_query)]
        if key == "transfer":
            with (output / "02-one-transfer-sparql.csv").open(
                    "w", newline="", encoding="utf-8-sig") as stream:
                writer = csv.writer(stream)
                writer.writerow(columns[:6])
                writer.writerows(rows)
            rows = rank(rows)
            explorer[key] = rank(explorer[key])
        results[stem] = rows
        with (output / f"{stem}.csv").open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.writer(stream)
            writer.writerow(columns)
            if key == "transfer":
                writer.writerows((*row[:7], " → ".join(row[7]), " → ".join(row[8]))
                                 for row in rows)
            else:
                writer.writerows(rows)
        render_result(output / f"{stem}.html", rows, len(reloaded), station_order)
        print(f"{stem}: {len(rows)} rows")

    direct_query = (ROOT / "queries/03-direct.rq").read_text(encoding="utf-8")
    direct = [(start, line, "", "", arrival, name)
              for start, line, arrival, name in (
                  tuple(map(str, row)) for row in reloaded.query(direct_query))]
    transfer_query = (ROOT / "queries/02-one-transfer.rq").read_text(encoding="utf-8")
    transfer_query = re.sub(r"^  VALUES .*\n", "", transfer_query, count=1, flags=re.M)
    transfer_query, removed = re.subn(
        r"^  FILTER NOT EXISTS \{.*?^  \}\n", "", transfer_query, count=1, flags=re.M | re.S)
    assert removed == 1
    candidates = [tuple(map(str, row)) for row in reloaded.query(transfer_query)]
    explorer["destination"] = rank(direct + candidates)
    evidence = {}
    for statement in reloaded.subjects(RDF.predicate, KG.servedBy):
        attraction = reloaded.value(statement, RDF.subject)
        stop = reloaded.value(statement, RDF.object)
        source = str(reloaded.value(statement, DCTERMS.source))
        name, arrival = (str(reloaded.value(node, RDFS.label)) for node in (attraction, stop))
        note = "前往午门入口" if name == "故宫博物院" else ""
        evidence.setdefault(name, {})[arrival] = [source, note]
    explorer["evidence"] = evidence
    temple = [row for row in explorer["destination"]
              if row[0] == "北京站" and row[5] == "天坛公园"]
    assert [(row[2], row[4], row[6]) for row in temple] == [
        ("崇文门", "天坛东门", 3), ("前门", "天桥", 4),
        ("雍和宫", "天坛东门", 13), ("鼓楼大街", "天桥", 15),
    ]
    palace = [row for row in explorer["destination"]
              if row[0] == "王府井" and row[5] == "故宫博物院"]
    assert {row[4] for row in palace if not row[2]} == {"天安门东", "天安门西"}
    mixed = [row for row in explorer["destination"]
             if row[0] == "北京站" and row[5] == "前门大街"]
    assert mixed and not mixed[0][2] and any(row[2] for row in mixed)
    assert all(row[4] in evidence[row[5]] for row in explorer["destination"])

    explorer['lines'] = [(label, sequence.split()) for _, label, _, sequence in lines]
    (output / 'network-data.js').write_text('window.metro = ' + json.dumps(explorer, ensure_ascii=False) + ';\n', encoding='utf-8')
    first, second = results.values()
    assert entities["Line"] == 28 and entities["Attraction"] == 35
    assert len({row[0] for row in explorer["index"]}) >= 16
    print("Transfer destinations:", len({row[5] for row in second}))
    assert ("1号线八通线", "天安门东", "故宫博物院") in first
    assert ("北京站", "2号线", "崇文门", "5号线", "天坛东门", "天坛公园") in [row[:6] for row in second]
    assert ("北京站", "2号线", "朝阳门", "6号线", "南锣鼓巷", "南锣鼓巷") in [row[:6] for row in second]
    assert {"前门大街", "雍和宫", "北京古观象台"}.isdisjoint(row[5] for row in second)
    assert [row for row in explorer["transfer"] if row[0] == "北京站"] == second
    station = lambda name: ID[f"station-{quote(name)}"]
    assert (station("积水潭"), KG["next-2"], station("西直门")) in reloaded
    assert (station("西直门"), KG["next-2"], station("积水潭")) in reloaded
    assert (station("三元桥"), KG["next-capital-airport"], station("3号航站楼")) in reloaded
    assert (station("3号航站楼"), KG["next-capital-airport"], station("三元桥")) not in reloaded
    assert (station("八角游乐园"), RDF.type, KG.Station) not in reloaded
    assert len(list(reloaded.objects(ID["poi-palace-museum"], KG.servedBy))) == 2
    assert len(list(reloaded.objects(ID["poi-temple-of-heaven"], KG.servedBy))) == 2
    for attraction, stop in reloaded.subject_objects(KG.servedBy):
        assert any(reloaded.value(statement, RDF.predicate) == KG.servedBy
                   and reloaded.value(statement, RDF.object) == stop
                   and reloaded.value(statement, DCTERMS.source)
                   for statement in reloaded.subjects(RDF.subject, attraction))
    temple = [row for row in second if row[4:6] == ("天坛东门", "天坛公园")]
    assert [(row[2], row[6]) for row in temple] == [("崇文门", 3), ("雍和宫", 13)]
    write_validation(ROOT / "图谱统计与验证.md", reloaded, KG, explorer["index"], second,
                     entities, links)
    print(f"Entities: {entities}; logical links: {links}; RDF triples: {len(reloaded)}")


if __name__ == "__main__":
    main()
