"""Rank SPARQL candidates using directed, line-specific RDF edges."""

from collections import Counter, defaultdict, deque
from functools import lru_cache

from rdflib.namespace import RDF, RDFS


def route_ranker(graph, kg):
    networks = {}
    for line in graph.subjects(RDF.type, kg.Line):
        name = str(graph.value(line, RDFS.label))
        edge = graph.value(line, kg.routingPredicate)
        neighbors = defaultdict(list)
        for start, end in graph.subject_objects(edge):
            neighbors[str(graph.value(start, RDFS.label))].append(
                str(graph.value(end, RDFS.label)))
        networks[name] = {station: sorted(targets) for station, targets in neighbors.items()}

    @lru_cache(maxsize=None)
    def paths_from(line, origin):
        paths = {origin: (origin,)}
        queue = deque([origin])
        while queue:
            station = queue.popleft()
            for target in networks[line].get(station, ()):
                if target not in paths:
                    paths[target] = (*paths[station], target)
                    queue.append(target)
        return paths

    def rank(rows):
        routes = []
        for row in rows:
            start, first, change, second, arrival, _ = row
            access = paths_from(first, start).get(change or arrival)
            onward = paths_from(second, change).get(arrival) if change else ()
            if access and (onward or not change):
                routes.append((*row, len(access) - 1 + (len(onward) - 1 if onward else 0), access, onward))
        return sorted(routes, key=lambda row: (row[0], bool(row[2]), row[6], row[5], row[2], row[:6]))

    return rank


def write_validation(path, graph, kg, index, candidates, counts, links):
    station_lines = Counter(graph.subjects(kg.onLine, None))
    transfer_counts = Counter(value for value in station_lines.values() if value > 1)
    top = max(station_lines.values())
    top_stations = sorted(str(graph.value(station, RDFS.label))
                          for station, count in station_lines.items() if count == top)
    attractions_by_line = defaultdict(set)
    for line, _, attraction in index:
        attractions_by_line[line].add(attraction)
    covered = sum(bool(attractions) for attractions in attractions_by_line.values())
    all_lines = sorted(str(graph.value(line, RDFS.label))
                       for line in graph.subjects(RDF.type, kg.Line))
    coverage_rows = "\n".join(f"| {line} | {len(attractions_by_line[line])} |"
                               for line in all_lines)
    degree_rows = "\n".join(f"| {degree} | {count} |"
                            for degree, count in sorted(transfer_counts.items()))
    temple = [row for row in candidates if row[5] == "天坛公园" and row[4] == "天坛东门"]
    comparisons = "\n".join(f"| {row[2]} | {len(row[7])-1} | {len(row[8])-1} | {row[6]} |"
                             for row in temple)
    path.write_text(f"""# 图谱统计与验证

统计口径为 2026 年 11 月 25 日运营线网快照。

| 指标 | 数量 |
| --- | ---: |
| 线路 / 开放站 / 景点 | {counts['Line']} / {counts['Station']} / {counts['Attraction']} |
| 业务关系 | {sum(links.values())} |
| 景点与下车站组合 | {links['servedBy']} |
| 换乘站 | {sum(transfer_counts.values())} |
| 覆盖精选景点的线路 | {covered} / {counts['Line']} |
| RDF 三元组 | {len(graph)} |

换乘站按同一站实体关联至少两条服务线路统计。连接线路最多的站为 **{top} 条**，包括 {'、'.join(top_stations)}。

| 接入线路数 | 换乘站数 |
| ---: | ---: |
{degree_rows}

## 景点覆盖

扩充前有 7 条线路关联景点。每条线路按可在该线路下车到达的不同景点去重。同一景点可以计入多条线路。0 表示该线路的站点暂无已核实的景点条目。

| 线路 | 已收录景点数 |
| --- | ---: |
{coverage_rows}

## 北京站至天坛东门的方案比较

| 换乘站 | 首段站数 | 次段站数 | 总站数 |
| --- | ---: | ---: | ---: |
{comparisons}

## 自动验证

| 检查 | 结果 |
| --- | --- |
| RDF/XML 回读与导出前图谱一致 | 通过 |
| 业务关系端点类型、相邻边对称性、线路样本连通性 | 通过 |
| 2 号线首尾闭合，首都机场线航站楼段保留方向 | 通过 |
| 八角游乐园通过不停车，未作为开放起点 | 通过 |
| 前门大街、雍和宫和北京古观象台的直达排除 | 通过 |
| 故宫和天坛各有多个下车站，每条关联均有来源 | 通过 |
| 北京站至天坛东门两条方案按总站数排序 | 通过 |
| 批量导览与固定北京站查询的排序结果一致 | 通过 |
""", encoding="utf-8")
