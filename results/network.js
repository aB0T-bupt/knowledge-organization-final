"use strict";

const { lines, index, transfer, destination, evidence } = window.metro;
const mode = document.getElementById("mode");
const line = document.getElementById("line");
const station = document.getElementById("station");
const attraction = document.getElementById("destination");
for (const name of Object.keys(evidence).sort((a, b) => a.localeCompare(b, "zh"))) {
  attraction.add(new Option(name, name));
}
attraction.value = "天坛公园";
const results = document.getElementById("matches");
const summary = document.getElementById("summary");
const stations = new Set(lines.flatMap(([, stops]) => stops));

for (const [name] of lines) line.add(new Option(name, name));
const options = document.getElementById("station-list");
for (const name of [...stations].sort((a, b) => a.localeCompare(b, "zh"))) {
  options.append(new Option(name, name));
}

function addRow(parent, first, second) {
  const row = document.createElement("li");
  row.className = "station";
  const label = document.createElement("strong");
  label.textContent = first;
  const value = document.createElement("span");
  value.textContent = second;
  row.append(label, value);
  parent.append(row);
}

function showResults() {
  const byLine = mode.value === "line";
  const byDestination = mode.value === "destination";
  document.getElementById("destination-field").hidden = !byDestination;
  document.getElementById("line-field").hidden = !byLine;
  document.getElementById("station-field").hidden = byLine;
  const start = station.value.trim();
  results.replaceChildren();
  if (!byLine && !stations.has(start)) {
    summary.textContent = "请输入或从建议中选择一个运营站名。";
    return;
  }

  const rows = byLine
    ? index.filter(([name]) => name === line.value)
    : byDestination
      ? destination.filter(row => row[0] === start && row[5] === attraction.value)
      : transfer.filter(([name]) => name === start);
  if (rows.length === 0) {
    summary.textContent = byDestination ? "该起点暂无直达或一次换乘方案。"
      : byLine ? "该线路暂无收录景点。" : "该起点暂无需要一次换乘的已收录景点。";
    return;
  }

  const list = document.createElement("ol");
  list.className = "stations";
  if (byLine) {
    const order = lines.find(([name]) => name === line.value)[1];
    const byStop = new Map();
    for (const [, stop, name] of rows) {
      if (!byStop.has(stop)) byStop.set(stop, []);
      byStop.get(stop).push(name);
    }
    for (const stop of order) {
      if (byStop.has(stop)) addRow(list, stop, byStop.get(stop).join("、"));
    }
    summary.textContent = `${rows.length} 个景点与下车站组合 · ${byStop.size} 个下车站`;
  } else {
    list.className = "route-ranking";
    for (const [, first, change, second, arrival, name, count, access, onward] of rows) {
      const item = document.createElement("li");
      const details = document.createElement("details");
      const title = document.createElement("summary");
      const connection = change ? change + "换乘" : count ? "直达" : "起点即下车站";
      title.textContent = count + " 站 · " + name + " · " + connection + " · " + arrival;
      details.append(title);
      details.open = byDestination && list.childElementCount === 0;
      for (const [service, stops] of [[first, access], [second, onward]]) {
        if (!stops.length) continue;
        const path = document.createElement("p");
        path.textContent = service + " · " + stops.join(" → ");
        details.append(path);
      }
      if (change === "巴沟" && [first, second].includes("西郊线")) {
        const interchange = document.createElement("p");
        const notice = document.createElement("a");
        notice.href = "https://jtw.beijing.gov.cn/xxgk/xwfbh/201912/t20191209_1007565.html";
        notice.textContent = "巴沟换乘需出站，经过非付费区";
        interchange.append(notice);
        details.append(interchange);
      }
      const [source, note] = evidence[name][arrival];
      const citation = document.createElement("p");
      if (note) {
        const entrance = document.createElement("a");
        entrance.href = "https://www.dpm.org.cn/Visit.html";
        entrance.textContent = note;
        citation.append(entrance, " · ");
      }
      const link = document.createElement("a");
      link.href = source;
      link.textContent = "查看下车站交通指引";
      citation.append(link);
      details.append(citation);
      item.append(details);
      list.append(item);
    }
    summary.textContent = `${rows.length} 个方案 · ${new Set(rows.map(row => row[5])).size} 个景点`;
  }
  results.append(list);
}

mode.addEventListener("change", showResults);
line.addEventListener("change", showResults);
attraction.addEventListener("change", showResults);
station.addEventListener("input", showResults);
showResults();
