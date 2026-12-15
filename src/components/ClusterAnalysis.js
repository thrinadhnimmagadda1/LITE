import React, { useMemo, useState } from 'react';
import { Scatter } from 'react-chartjs-2';
import { Chart as ChartJS, LinearScale, PointElement, Tooltip, Legend } from 'chart.js';

ChartJS.register(LinearScale, PointElement, Tooltip, Legend);

const COLORS = ['#2563eb', '#16a34a', '#ea580c', '#9333ea', '#db2777', '#0891b2', '#65a30d', '#dc2626'];
const topicFor = (paper) => paper.topicLabel || paper.topic_label || paper.Cluster || paper.cluster || 'Uncategorized';
const publicationTime = (paper) => {
  const date = new Date(paper._original?.published || paper.published || paper.line2?.replace('Published: ', ''));
  return Number.isNaN(date.getTime()) ? null : date.getFullYear() + (date.getTime() - new Date(date.getFullYear(), 0, 1).getTime()) / (new Date(date.getFullYear() + 1, 0, 1) - new Date(date.getFullYear(), 0, 1));
};

export default function ClusterAnalysis({ papers = [], searchQuery, optionalKeywords, onPaperSelect, onRunClustering }) {
  const [mode, setMode] = useState('auto');
  const [clusterCount, setClusterCount] = useState(8);
  const topics = useMemo(() => {
    const groups = new Map();
    papers.forEach((paper) => {
      const name = topicFor(paper);
      if (!groups.has(name)) groups.set(name, { name, papers: [], keywords: new Set() });
      const group = groups.get(name);
      group.papers.push(paper);
      String(paper.topicKeywords || paper.topic_keywords || '').split(/[;,]/).map((word) => word.trim()).filter(Boolean).forEach((word) => group.keywords.add(word));
    });
    return [...groups.values()].map((group) => ({ ...group, keywords: [...group.keywords].slice(0, 5) })).sort((a, b) => b.papers.length - a.papers.length);
  }, [papers]);

  const chartData = useMemo(() => ({ datasets: topics.map((topic, index) => ({
    label: topic.name,
    backgroundColor: COLORS[index % COLORS.length],
    pointRadius: 5,
    pointHoverRadius: 7,
    data: topic.papers.map((paper) => {
      return { x: publicationTime(paper), y: index + 1, paper };
    }).filter(point => point.x !== null),
  })) }), [topics]);

  const years = papers.map(publicationTime).filter(value => value !== null);
  const minYear = years.length ? Math.min(...years) - 0.2 : new Date().getFullYear() - 1;
  const maxYear = years.length ? Math.max(...years) + 0.2 : new Date().getFullYear() + 1;

  return <section className="space-y-6">
    <div className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
        <div><p className="text-sm font-semibold text-indigo-600">CLUSTERING ANALYSIS</p><h2 className="text-2xl font-bold text-slate-900">Research topics for {searchQuery || 'your paper set'}</h2><p className="mt-1 text-sm text-slate-600">Group papers by semantic similarity and inspect how topics evolve over time.</p></div>
        <span className="text-sm font-medium text-slate-600">{papers.length} papers analysed</span>
      </div>
      <div className="mt-6 grid gap-4 lg:grid-cols-3 lg:items-end">
        <label className="text-sm font-semibold text-slate-700">Clustering method<select value={mode} onChange={(event) => setMode(event.target.value)} className="mt-2 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900"><option value="auto">Auto-detect topics (HDBSCAN)</option><option value="custom">Specify number of topics (Agglomerative)</option></select></label>
        <label className={`text-sm font-semibold text-slate-700 ${mode === 'auto' ? 'opacity-50' : ''}`}>Number of topics<input type="number" min="2" max="20" value={clusterCount} disabled={mode === 'auto'} onChange={(event) => setClusterCount(Math.min(20, Math.max(2, Number(event.target.value) || 2)))} className="mt-2 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 disabled:bg-slate-100" /></label>
        <button type="button" onClick={() => onRunClustering?.({ clusteringMode: mode === 'auto' ? 'hdbscan' : 'agglomerative', clusterCount: mode === 'custom' ? clusterCount : null })} className="rounded-md bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700">Run clustering</button>
      </div>
      {optionalKeywords && <p className="mt-3 text-xs text-slate-500">Refinement keywords: {optionalKeywords}</p>}
    </div>
    <div className="grid gap-4 sm:grid-cols-3"><Metric label="Papers" value={papers.length} /><Metric label="Discovered topics" value={topics.filter((topic) => topic.name !== 'Uncategorized').length} /><Metric label="Selected mode" value={mode === 'auto' ? 'Auto' : `${clusterCount} topics`} /></div>
    <div className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm"><h3 className="text-lg font-bold text-slate-900">Generated topics and keywords</h3><div className="mt-5 grid gap-4 md:grid-cols-2 xl:grid-cols-3">{topics.map((topic) => <button key={topic.name} type="button" onClick={() => onPaperSelect?.(topic.papers[0].id)} className="rounded-md border border-slate-200 p-4 text-left hover:border-indigo-400 hover:shadow-sm"><div className="flex items-center justify-between gap-3"><span className="font-semibold text-slate-900">{topic.name}</span><span className="text-xs font-medium text-slate-500">{topic.papers.length} papers</span></div><div className="mt-3 flex flex-wrap gap-2">{topic.keywords.length ? topic.keywords.map((keyword) => <span key={keyword} className="rounded-full bg-indigo-50 px-2 py-1 text-xs text-indigo-700">{keyword}</span>) : <span className="text-xs text-slate-500">No keywords available</span>}</div></button>)}</div></div>
    <div className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm"><h3 className="text-lg font-bold text-slate-900">Evolution of research topics over time</h3><p className="mt-1 text-sm text-slate-600">Each point is one paper. Click a point to find it in the results list.</p><div className="mt-5" style={{ height: 440 }}>{papers.length ? <Scatter data={chartData} options={{ maintainAspectRatio: false, onClick: (_, elements, chart) => { if (elements.length) onPaperSelect?.(chart.data.datasets[elements[0].datasetIndex].data[elements[0].index].paper.id); }, plugins: { legend: { position: 'right', labels: { boxWidth: 10, font: { size: 11 } } } }, scales: { x: { type: 'linear', min: minYear, max: maxYear, ticks: { stepSize: 1, callback: (value) => String(Math.round(value)) }, title: { display: true, text: 'Publication year' } }, y: { min: 0.5, max: Math.max(1.5, topics.length + 0.5), ticks: { stepSize: 1, callback: (value) => topics[value - 1]?.name || '' }, title: { display: true, text: 'Semantic topic' } } } }} /> : <div className="grid h-full place-items-center text-slate-500">Run a search to generate topic analysis.</div>}</div></div>
  </section>;
}

function Metric({ label, value }) {
  return <div className="rounded-lg border border-slate-200 bg-white px-5 py-4 shadow-sm"><p className="text-xs font-semibold uppercase text-slate-500">{label}</p><p className="mt-1 text-2xl font-bold text-slate-900">{value}</p></div>;
}
