import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  FiArrowDown,
  FiArrowLeft,
  FiArrowRight,
  FiArrowUpRight,
  FiBookOpen,
  FiBookmark,
  FiCheck,
  FiChevronDown,
  FiDownload,
  FiFileText,
  FiGrid,
  FiLayers,
  FiLoader,
  FiMessageSquare,
  FiPlus,
  FiRefreshCw,
  FiSearch,
  FiSend,
  FiSettings,
  FiTrendingUp,
  FiX,
} from "react-icons/fi";
import { Scatter } from "react-chartjs-2";
import {
  Chart as ChartJS,
  LinearScale,
  PointElement,
  Tooltip,
  Legend,
} from "chart.js";
import {
  workspaceRequest,
  askWorkspacePaper as askPaperQuestion,
  prepareWorkspacePaper as preparePaperRAG,
} from "../services/workspace";
import "./ResearchWorkspace.css";

ChartJS.register(LinearScale, PointElement, Tooltip, Legend);
const COLORS = [
  "#218268",
  "#d17b52",
  "#6883b6",
  "#a276ac",
  "#b09b43",
  "#4a969e",
  "#ba7181",
  "#718c53",
];
const MODELS = [
  ["mlx_lora", "Qwen + Research LoRA"],
  ["mlx_base", "Qwen base"],
  ["ollama", "Llama · Ollama"],
  ["bedrock", "Amazon Bedrock"],
];
const topicOf = (paper) =>
  paper.topic_label ||
  paper.cluster_label ||
  (paper.cluster != null ? `Cluster ${paper.cluster}` : "Uncategorized");
const wordsOf = (paper) =>
  String(paper.topic_keywords || "")
    .split(";")
    .map((word) => word.trim())
    .filter(Boolean);
const dateOf = (paper) => {
  if (paper.published) {
    const date = new Date(paper.published);
    if (!Number.isNaN(+date)) return date;
  }
  if (paper.Year && paper.Month) {
    const date = new Date(`${paper.Month} 1, ${paper.Year}`);
    if (!Number.isNaN(+date)) return date;
  }
  return null;
};
const displayDate = (paper) =>
  dateOf(paper)?.toLocaleDateString("en-US", {
    month: "short",
    year: "numeric",
  }) || "Date unavailable";
const safeUrl = (url) => (/^https?:\/\//i.test(url || "") ? url : null);
export default function ResearchWorkspace() {
  const [papers, setPapers] = useState([]);
  const [view, setView] = useState("papers");
  const [collection, setCollection] = useState("explore");
  const [query, setQuery] = useState("");
  const [keywords, setKeywords] = useState([]);
  const [matchMode, setMatchMode] = useState("all");
  const uniqueKeywords = (values) => [
    ...new Map(
      values
        .map((value) => value.trim())
        .filter(Boolean)
        .map((value) => [value.toLowerCase(), value]),
    ).values(),
  ];
  const searchKeywords = uniqueKeywords([...keywords, ...query.split(",")]);
  function addKeywords(value = query) {
    const next = uniqueKeywords([...keywords, ...value.split(",")]);
    if (next.length > 20 || next.some((term) => term.length > 120)) {
      setError("Use up to 20 keywords, with no more than 120 characters each.");
      return;
    }
    setKeywords(next);
    setQuery("");
  }
  const [activeQuery, setActiveQuery] = useState("");
  const [localQuery, setLocalQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [topic, setTopic] = useState("all");
  const [sort, setSort] = useState("newest");
  const [year, setYear] = useState("all");
  const [selectedId, setSelectedId] = useState(null);
  const [readerTab, setReaderTab] = useState("abstract");
  const [saved, setSaved] = useState([]);
  const [refinedIds, setRefinedIds] = useState(null);
  const [refinement, setRefinement] = useState("");
  const [interpretation, setInterpretation] = useState([]);
  const [expiresAt, setExpiresAt] = useState(null);
  const [settings, setSettings] = useState(false);
  const [mode, setMode] = useState("hdbscan");
  const [count, setCount] = useState(8);
  const [reduction, setReduction] = useState("none");
  const [page, setPage] = useState(1);
  const searchAbort = useRef(null);

  async function loadPapers(signal) {
    const first = await workspaceRequest("", undefined, signal);
    const rows = first.papers || [];
    setPapers(rows);
    setInterpretation(first.interpretation || []);
    setExpiresAt(first.expires_at || null);
    return rows;
  }

  useEffect(() => {
    const controller = new AbortController();
    loadPapers(controller.signal)
      .catch((err) => {
        if (err.name !== "AbortError") setError(err.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => {
      controller.abort();
      searchAbort.current?.abort();
    };
  }, []);
  useEffect(() => {
    if (!expiresAt) return;
    const timer = setTimeout(() => {
      searchAbort.current?.abort();
      setPapers([]);
      setSaved([]);
      setRefinedIds(null);
      setSelectedId(null);
      setError("Workspace expired. Start a new search.");
    }, Math.max(0, expiresAt * 1000 - Date.now()));
    return () => clearTimeout(timer);
  }, [expiresAt]);
  useEffect(() => {
    setPage(1);
  }, [topic, localQuery, collection, year]);

  async function search(event) {
    event?.preventDefault();
    if (!searchKeywords.length || searching) return;
    if (
      searchKeywords.length > 20 ||
      searchKeywords.some((term) => term.length > 120)
    ) {
      setError("Use up to 20 keywords, with no more than 120 characters each.");
      return;
    }
    const submittedKeywords = searchKeywords;
    setKeywords(submittedKeywords);
    setQuery("");
    const controller = new AbortController();
    searchAbort.current = controller;
    setSearching(true);
    setError("");
    setNotice("Retrieving papers and discovering topics…");
    try {
      const job = await workspaceRequest("search", {
          search_terms: submittedKeywords,
          match_mode: matchMode,
          keywords: [],
          clustering_mode: mode,
          reduction,
          ...(mode === "agglomerative" ? { cluster_count: count } : {}),
      }, controller.signal);
      setPapers([]);
      setSaved([]);
      setRefinedIds(null);
      setRefinement("");
      setInterpretation(job.interpretation || []);
      if (!job.revision)
        throw new Error(
          "The backend did not start a processing job. Check the server configuration.",
        );
      let complete = false;
      let matched = 0;
      for (let attempt = 0; attempt < 240; attempt++) {
        await new Promise((resolve, reject) => {
          const abort = () => {
            clearTimeout(timer);
            reject(new DOMException("Cancelled", "AbortError"));
          };
          const timer = setTimeout(() => {
            controller.signal.removeEventListener("abort", abort);
            resolve();
          }, 2500);
          controller.signal.addEventListener("abort", abort, { once: true });
        });
        const result = await workspaceRequest("", undefined, controller.signal);
        if (result.revision !== job.revision) throw new Error("The active search changed.");
        setPapers(result.papers || []);
        setNotice(result.phase === "clustering" ? "Papers ready. Discovering topics…" : "Retrieving papers…");
        if (result.status === "failed")
          throw new Error(
            result.error || "Paper processing failed. Please retry.",
          );
        if (result.status === "completed") {
          matched = result.papers.length;
          complete = true;
          break;
        }
      }
      if (!complete)
        throw new Error(
          "This search is taking longer than expected. Refresh the collection to check for completed results.",
        );
      if (matched > 0) await loadPapers(controller.signal);
      else setPapers([]);
      setActiveQuery(
        submittedKeywords.join(matchMode === "all" ? " + " : " / "),
      );
      setTopic("all");
      setYear("all");
      setLocalQuery("");
      setSelectedId(null);
      setCollection("explore");
      setPage(1);
      setSettings(false);
      setNotice("Collection updated.");
    } catch (err) {
      if (err.name !== "AbortError") setError(err.message);
      else setNotice("Stopped waiting. Processing may continue on the server.");
    } finally {
      setSearching(false);
      setNotice("");
    }
  }

  const library = useMemo(
    () => (collection === "saved" ? saved : refinedIds === null ? papers : papers.filter((paper) => refinedIds.includes(paper.id))),
    [collection, saved, papers, refinedIds],
  );
  const topics = useMemo(() => {
    const groups = new Map();
    library.forEach((paper) => {
      const name = topicOf(paper);
      if (!groups.has(name))
        groups.set(name, { name, papers: [], keywords: new Set() });
      const group = groups.get(name);
      group.papers.push(paper);
      wordsOf(paper).forEach((word) => group.keywords.add(word));
    });
    return [...groups.values()]
      .sort((a, b) => b.papers.length - a.papers.length)
      .map((group, index) => ({
        ...group,
        color: COLORS[index % COLORS.length],
        keywords: [...group.keywords].slice(0, 5),
      }));
  }, [library]);
  const topicColors = Object.fromEntries(
    topics.map((group) => [group.name, group.color]),
  );
  const years = [
    ...new Set(
      library.map((paper) => dateOf(paper)?.getFullYear()).filter(Boolean),
    ),
  ].sort((a, b) => b - a);
  const filtered = useMemo(
    () =>
      library
        .filter(
          (paper) =>
            (topic === "all" || topicOf(paper) === topic) &&
            (year === "all" || String(dateOf(paper)?.getFullYear()) === year) &&
            `${paper.title} ${paper.abstract} ${paper.authors}`
              .toLowerCase()
              .includes(localQuery.toLowerCase()),
        )
        .sort((a, b) =>
          sort === "title"
            ? a.title.localeCompare(b.title)
            : sort === "oldest"
              ? (dateOf(a)?.getTime() || 0) - (dateOf(b)?.getTime() || 0)
              : (dateOf(b)?.getTime() || 0) - (dateOf(a)?.getTime() || 0),
        ),
    [library, topic, year, localQuery, sort],
  );
  const selected = [...papers, ...saved].find(
    (paper) => paper.id === selectedId,
  );
  const pageCount = Math.max(1, Math.ceil(filtered.length / 12));
  const visible = filtered.slice(
    (Math.min(page, pageCount) - 1) * 12,
    Math.min(page, pageCount) * 12,
  );
  const isSaved = (id) => saved.some((paper) => paper.id === id);
  const toggleSave = (paper) =>
    setSaved((current) =>
      current.some((item) => item.id === paper.id)
        ? current.filter((item) => item.id !== paper.id)
        : [...current, paper],
    );
  const openPaper = (paper) => {
    setSelectedId(paper.id);
    setReaderTab("abstract");
  };
  const exportPapers = () => {
    const blob = new Blob([JSON.stringify(filtered, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "lite-research-papers.json";
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="research-app">
      <aside className="workspace-sidebar">
        <a href="/results" className="workspace-brand">
          <span className="brand-mark">
            <FiLayers />
          </span>
          LITE<span className="brand-period">.</span>
        </a>
        <div className="workspace-label">RESEARCH WORKSPACE</div>
        <nav className="primary-nav" aria-label="Workspace">
          <button
            className={
              collection === "explore" && view !== "assistant" ? "selected" : ""
            }
            onClick={() => {
              setCollection("explore");
              setTopic("all");
              setView("papers");
            }}
          >
            <FiGrid />
            Explore papers
            <FiArrowUpRight className="nav-end" />
          </button>
          <button
            className={
              collection === "saved" && view !== "assistant" ? "selected" : ""
            }
            onClick={() => {
              setCollection("saved");
              setTopic("all");
              setView("papers");
            }}
          >
            <FiBookmark />
            Saved papers<span className="nav-count">{saved.length}</span>
          </button>
          <button
            className={view === "assistant" ? "selected" : ""}
            onClick={() => setView("assistant")}
          >
            <FiMessageSquare />
            Research assistant
          </button>
        </nav>
        <div className="sidebar-divider" />
        <div className="sidebar-topic-heading">
          <span className="workspace-label">IN THIS COLLECTION</span>
          <span>{topics.length}</span>
        </div>
        <nav className="topic-nav" aria-label="Topic filters">
          <button
            className={topic === "all" ? "active" : ""}
            onClick={() => setTopic("all")}
          >
            <FiLayers />
            All topics<span>{library.length}</span>
          </button>
          {topics.map((group) => (
            <button
              key={group.name}
              className={topic === group.name ? "active" : ""}
              onClick={() => {
                setTopic(group.name);
                if (view === "assistant") setView("papers");
              }}
            >
              <i style={{ background: group.color }} />
              <span className="topic-name">{group.name}</span>
              <span>{group.papers.length}</span>
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <span className="sidebar-avatar">R</span>
          <div>
            <strong>Research workspace</strong>
            <span>Local collection</span>
          </div>
          <FiBookOpen />
        </div>
      </aside>

      <div className="workspace-body">
        <header className="workspace-header">
          <div className="breadcrumb">
            Workspace <span>/</span>{" "}
            <strong>
              {collection === "saved" ? "Saved papers" : "Literature explorer"}
            </strong>
          </div>
          <span className="header-badge">
            <span />
            arXiv collection
          </span>
        </header>
        <main className="workspace-main">
          <div className="page-heading">
            <div>
              <div className="eyebrow">DISCOVER. CONNECT. UNDERSTAND.</div>
              <h1>
                {collection === "saved"
                  ? "Your reading collection"
                  : "A clearer view of research"}
                <span>.</span>
              </h1>
              <p>
                {collection === "saved"
                  ? "The papers you want to come back to."
                  : "Follow the ideas. Find the connections. Go deeper into the papers."}
              </p>
            </div>
            <button
              className="secondary-button export-button"
              onClick={exportPapers}
              disabled={!filtered.length}
            >
              <FiDownload />
              Export papers
            </button>
          </div>

          <form className="workspace-search" onSubmit={search}>
            <FiSearch />
            <div className="keyword-entry">
              {keywords.map((term) => (
                <span className="keyword-chip" key={term.toLowerCase()}>
                  {term}
                  <button
                    type="button"
                    aria-label={`Remove keyword ${term}`}
                    title={`Remove ${term}`}
                    disabled={searching}
                    onClick={() =>
                      setKeywords((current) =>
                        current.filter((value) => value !== term),
                      )
                    }
                  >
                    <FiX />
                  </button>
                </span>
              ))}
              <input
                aria-label="Search arXiv"
                value={query}
                disabled={searching}
                onChange={(event) => {
                  const value = event.target.value;
                  if (value.endsWith(",")) addKeywords(value);
                  else setQuery(value);
                }}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && query.trim()) {
                    event.preventDefault();
                    addKeywords();
                  } else if (
                    event.key === "Backspace" &&
                    !query &&
                    keywords.length
                  )
                    setKeywords((current) => current.slice(0, -1));
                }}
                placeholder={
                  keywords.length
                    ? "Add another keyword…"
                    : "Add keywords or phrases…"
                }
              />
            </div>
            <button
              type="button"
              className="icon-button"
              aria-label="Add keyword"
              title="Add keyword"
              onClick={() => addKeywords()}
              disabled={searching || !query.trim()}
            >
              <FiPlus />
            </button>
            <button
              type="button"
              className={`icon-button search-settings ${settings ? "is-on" : ""}`}
              title="Search and clustering settings"
              aria-label="Search and clustering settings"
              aria-expanded={settings}
              onClick={() => setSettings(!settings)}
            >
              <FiSettings />
            </button>
            <button
              type="submit"
              className="primary-button"
              disabled={searching || !searchKeywords.length}
            >
              {searching ? <FiLoader className="spin" /> : <FiSearch />}
              <span>{searching ? "Searching" : "Search papers"}</span>
              <FiArrowRight />
            </button>
          </form>
          <div className="keyword-match-row">
            <label>
              Keyword matching
              <select
                aria-label="Keyword matching"
                value={matchMode}
                disabled={searching}
                onChange={(event) => setMatchMode(event.target.value)}
              >
                <option value="all">Match all (AND)</option>
                <option value="any">Match any (OR)</option>
              </select>
            </label>
            <span>{searchKeywords.length} / 20 keywords</span>
            {keywords.length > 0 && (
              <button
                type="button"
                disabled={searching}
                onClick={() => {
                  setKeywords([]);
                  setQuery("");
                }}
              >
                Clear keywords
              </button>
            )}
          </div>
          {settings && (
            <div className="search-options">
              <label>
                Clustering method
                <select
                  value={mode}
                  onChange={(event) => setMode(event.target.value)}
                >
                  <option value="hdbscan">Automatic · HDBSCAN</option>
                  <option value="agglomerative">
                    Choose count · Agglomerative
                  </option>
                </select>
              </label>
              <label>
                Topic count
                <input
                  aria-label="Topic count"
                  type="number"
                  min="2"
                  max="20"
                  disabled={mode !== "agglomerative"}
                  value={count}
                  onChange={(event) =>
                    setCount(
                      Math.max(
                        2,
                        Math.min(20, Number(event.target.value) || 2),
                      ),
                    )
                  }
                />
              </label>
              <span>
                MiniLM embeddings
                <span className="option-dot">·</span>c-TF-IDF labels
              </span>
              <label>
                Dimensionality reduction
                <select aria-label="Dimensionality reduction" value={reduction} onChange={(event) => setReduction(event.target.value)}>
                  <option value="none">None · original embeddings</option>
                  <option value="pca">PCA</option>
                  <option value="umap">UMAP</option>
                </select>
              </label>
            </div>
          )}
          {error && (
            <div className="workspace-alert" role="alert">
              {error}
              <button
                className="icon-button"
                aria-label="Dismiss error"
                onClick={() => setError("")}
              >
                <FiX />
              </button>
            </div>
          )}
          {notice && (
            <div className="workspace-notice" role="status">
              {searching ? <FiLoader className="spin" /> : <FiCheck />}
              {notice}
              {searching && (
                <button onClick={() => searchAbort.current?.abort()}>
                  Stop waiting
                </button>
              )}
            </div>
          )}
          {interpretation.length > 0 && <p className="query-interpretation">{interpretation.map((group) => `(${group.join(" OR ")})`).join(matchMode === "all" ? " AND " : " OR ")}</p>}

          <div className="collection-summary">
            <span>
              <FiFileText />
              <strong>{library.length}</strong> papers
            </span>
            <span>
              <FiLayers />
              <strong>{topics.length}</strong> research topics
            </span>
            <span>
              <FiTrendingUp />
              {years.length
                ? `${years[years.length - 1]}${years.length > 1 ? ` — ${years[0]}` : ""}`
                : "No publication dates"}
            </span>
            <div className="summary-source">
              {activeQuery ? (
                <>
                  Results for <strong>“{activeQuery}”</strong>
                </>
              ) : (
                "Latest available collection"
              )}
            </div>
          </div>

          <div className="view-toolbar">
            <div
              className="view-tabs"
              role="tablist"
              aria-label="Research views"
            >
              {[
                ["papers", FiFileText, "Papers"],
                ["topics", FiLayers, "Topics"],
                ["timeline", FiTrendingUp, "Timeline"],
                ["assistant", FiMessageSquare, "Ask research"],
              ].map(([id, Icon, title]) => (
                <button
                  role="tab"
                  aria-selected={view === id}
                  key={id}
                  onClick={() => setView(id)}
                  className={view === id ? "active" : ""}
                >
                  <Icon />
                  {title}
                  {id === "papers" && <span>{library.length}</span>}
                </button>
              ))}
            </div>
            <button
              className="icon-button"
              title="Refresh collection"
              aria-label="Refresh collection"
              disabled={loading || searching}
              onClick={async () => {
                setLoading(true);
                setError("");
                try {
                  await loadPapers();
                } catch (err) {
                  setError(err.message);
                } finally {
                  setLoading(false);
                }
              }}
            >
              <FiRefreshCw className={loading ? "spin" : ""} />
            </button>
          </div>

          {loading ? (
            <div className="workspace-loading">
              <FiLoader className="spin" />
              <h2>Opening your research collection</h2>
              <p>Loading papers and topic assignments.</p>
            </div>
          ) : view === "assistant" ? (
            <CorpusAssistant
              paperIds={filtered.map((paper) => paper.id)}
              total={papers.length}
              onRefine={(result, text) => {
                setRefinedIds(result.paper_ids);
                setRefinement(text);
                setTopic("all");
                setYear("all");
                setLocalQuery("");
                setCollection("explore");
                setView("papers");
                setPage(1);
              }}
            />
          ) : (
            <>
              <div className="results-tools">
                {refinedIds !== null && <div className="refinement-status"><span>{library.length} / {papers.length} · {refinement}</span><button type="button" className="icon-button" title="Clear topic refinement" aria-label="Clear topic refinement" onClick={() => { setRefinedIds(null); setRefinement(""); }}><FiX /></button></div>}
                <div className="filter-input">
                  <FiSearch />
                  <input
                    aria-label="Filter current papers"
                    placeholder="Filter this collection…"
                    value={localQuery}
                    onChange={(event) => setLocalQuery(event.target.value)}
                  />
                </div>
                <div className="result-filter-selects">
                  <select
                    aria-label="Publication year"
                    value={year}
                    onChange={(event) => setYear(event.target.value)}
                  >
                    <option value="all">All years</option>
                    {years.map((value) => (
                      <option key={value} value={value}>
                        {value}
                      </option>
                    ))}
                  </select>
                  <select
                    aria-label="Sort papers"
                    value={sort}
                    onChange={(event) => setSort(event.target.value)}
                  >
                    <option value="newest">Newest first</option>
                    <option value="oldest">Oldest first</option>
                    <option value="title">Title A–Z</option>
                  </select>
                </div>
              </div>
              {topic !== "all" && (
                <div className="active-topic">
                  <span style={{ background: topicColors[topic] }} />
                  {topic}
                  <button
                    className="icon-button"
                    aria-label="Clear topic filter"
                    onClick={() => setTopic("all")}
                  >
                    <FiX />
                  </button>
                </div>
              )}
              {view === "topics" ? (
                <TopicGrid
                  topics={topics.filter(
                    (group) => topic === "all" || group.name === topic,
                  )}
                  onSelect={(name) => {
                    setTopic(name);
                    setView("papers");
                  }}
                />
              ) : view === "timeline" ? (
                <Timeline
                  papers={filtered}
                  colors={topicColors}
                  onSelect={openPaper}
                />
              ) : (
                <div className="paper-table">
                  <div className="table-heading">
                    <span>
                      PUBLICATION{" "}
                      <span className="muted">/ {filtered.length} papers</span>
                    </span>
                    <span>TOPIC</span>
                    <span>
                      PUBLISHED <FiArrowDown />
                    </span>
                  </div>
                  {visible.map((paper, index) => (
                    <article
                      key={paper.id}
                      className={`paper-row ${selectedId === paper.id ? "selected" : ""}`}
                    >
                      <div className="paper-number">
                        {String((page - 1) * 12 + index + 1).padStart(2, "0")}
                      </div>
                      <div className="paper-info">
                        <button
                          className="paper-title"
                          onClick={() => openPaper(paper)}
                        >
                          {paper.title}
                        </button>
                        <p className="paper-authors">
                          {Array.isArray(paper.authors)
                            ? paper.authors.join(", ")
                            : String(
                                paper.authors || "Unknown authors",
                              ).replaceAll(";", ",")}
                        </p>
                        <p className="paper-excerpt">
                          {paper.abstract || "No abstract available."}
                        </p>
                        <div className="paper-row-actions">
                          <button onClick={() => openPaper(paper)}>
                            <FiBookOpen />
                            Read paper
                          </button>
                          <button
                            onClick={() => {
                              setSelectedId(paper.id);
                              setReaderTab("chat");
                            }}
                          >
                            <FiMessageSquare />
                            Ask paper
                          </button>
                        </div>
                      </div>
                      <button
                        className="topic-tag"
                        style={{ "--topic-color": topicColors[topicOf(paper)] }}
                        onClick={() => setTopic(topicOf(paper))}
                      >
                        <span />
                        {topicOf(paper)}
                      </button>
                      <div className="paper-date">
                        {displayDate(paper)}
                        <button
                          className={`icon-button ${isSaved(paper.id) ? "saved" : ""}`}
                          title={
                            isSaved(paper.id) ? "Unsave paper" : "Save paper"
                          }
                          aria-label={`${isSaved(paper.id) ? "Unsave" : "Save"} ${paper.title}`}
                          onClick={() => toggleSave(paper)}
                        >
                          <FiBookmark />
                        </button>
                      </div>
                    </article>
                  ))}
                  {!filtered.length && (
                    <EmptyState
                      saved={collection === "saved"}
                      onReset={() => {
                        setLocalQuery("");
                        setTopic("all");
                        setYear("all");
                      }}
                    />
                  )}
                  <footer className="table-footer">
                    <span>
                      {filtered.length
                        ? `${(Math.min(page, pageCount) - 1) * 12 + 1}–${Math.min(Math.min(page, pageCount) * 12, filtered.length)} of ${filtered.length} papers`
                        : "No papers"}
                      <span className="footer-dot">·</span>arXiv
                    </span>
                    <div>
                      <button
                        className="icon-button"
                        aria-label="Previous page"
                        disabled={page <= 1}
                        onClick={() => setPage(page - 1)}
                      >
                        <FiArrowLeft />
                      </button>
                      <span>
                        {Math.min(page, pageCount)} / {pageCount}
                      </span>
                      <button
                        className="icon-button"
                        aria-label="Next page"
                        disabled={page >= pageCount}
                        onClick={() => setPage(page + 1)}
                      >
                        <FiArrowRight />
                      </button>
                    </div>
                  </footer>
                </div>
              )}
            </>
          )}
          <footer className="workspace-footer">
            <span>
              <FiLayers />
              LITE · Literature intelligence
            </span>
            <span>
              ELIOT-inspired exploration<span className="footer-dot">·</span>
              <a
                href="https://arxiv.org/abs/2605.27610"
                target="_blank"
                rel="noreferrer"
              >
                Methodology <FiArrowUpRight />
              </a>
            </span>
          </footer>
        </main>
      </div>
      {selected && (
        <>
          <button
            className="reader-backdrop"
            tabIndex="-1"
            aria-label="Dismiss paper overlay"
            onClick={() => setSelectedId(null)}
          />
          <PaperReader
            key={selected.id}
            paper={selected}
            tab={readerTab}
            setTab={setReaderTab}
            saved={isSaved(selected.id)}
            onSave={() => toggleSave(selected)}
            onClose={() => setSelectedId(null)}
            color={topicColors[topicOf(selected)] || COLORS[0]}
          />
        </>
      )}
    </div>
  );
}

function EmptyState({ saved, onReset }) {
  return (
    <div className="empty-state">
      <FiBookOpen />
      <h2>
        {saved ? "Your next good read belongs here" : "No matching papers"}
      </h2>
      <p>
        {saved
          ? "Save a paper from Explore to add it to this collection."
          : "Try another filter or start a new arXiv search."}
      </p>
      <button className="secondary-button" onClick={onReset}>
        Clear filters
      </button>
    </div>
  );
}

function TopicGrid({ topics, onSelect }) {
  return (
    <div className="topic-grid">
      {topics.map((topic, index) => (
        <button
          key={topic.name}
          onClick={() => onSelect(topic.name)}
          className="topic-tile"
          style={{ "--topic-color": topic.color }}
        >
          <div className="topic-tile-top">
            <span>TOPIC {String(index + 1).padStart(2, "0")}</span>
            <FiArrowUpRight />
          </div>
          <h2>
            <i />
            {topic.name}
          </h2>
          <div className="topic-keywords">
            {topic.keywords.length ? (
              topic.keywords.map((word) => <span key={word}>{word}</span>)
            ) : (
              <span>Keyword labels available after a new clustering run</span>
            )}
          </div>
          <footer>
            <span>{topic.papers.length} papers</span>
            <span>
              Explore topic <FiArrowRight />
            </span>
          </footer>
        </button>
      ))}
      {!topics.length && <EmptyState onReset={() => {}} />}
    </div>
  );
}

function Timeline({ papers, colors, onSelect }) {
  const topics = [...new Set(papers.map(topicOf))];
  const dated = papers.filter(dateOf);
  const data = {
    datasets: topics.map((topic, index) => ({
      label: topic,
      backgroundColor: colors[topic],
      pointRadius: 4,
      pointHoverRadius: 7,
      data: dated
        .filter((paper) => topicOf(paper) === topic)
        .map((paper, paperIndex) => ({
          x: +dateOf(paper),
          y: index + 1 + ((paperIndex % 5) - 2) * 0.065,
          paper,
        })),
    })),
  };
  if (!dated.length)
    return (
      <div className="empty-state">
        <FiTrendingUp />
        <h2>No publication dates available</h2>
        <p>The timeline will appear when dated papers are available.</p>
      </div>
    );
  return (
    <section className="timeline-section">
      <div className="section-heading">
        <div>
          <h2>Ideas, over time</h2>
          <p>
            {dated.length} dated papers across {topics.length} topics
          </p>
        </div>
        <span className="chart-key">
          <i />
          One dot, one paper
        </span>
      </div>
      <div
        className="timeline-chart"
        style={{ height: Math.max(360, topics.length * 58) }}
      >
        <Scatter
          data={data}
          options={{
            maintainAspectRatio: false,
            animation: false,
            onClick: (_, points, chart) => {
              if (points.length)
                onSelect(
                  chart.data.datasets[points[0].datasetIndex].data[
                    points[0].index
                  ].paper,
                );
            },
            plugins: {
              legend: { display: false },
              tooltip: {
                callbacks: {
                  title: (items) => items[0].raw.paper.title,
                  label: (item) =>
                    `${topicOf(item.raw.paper)} · ${displayDate(item.raw.paper)}`,
                },
              },
            },
            scales: {
              x: {
                type: "linear",
                ticks: {
                  maxTicksLimit: 6,
                  callback: (value) =>
                    new Date(value).toLocaleDateString("en-US", {
                      month: "short",
                      year: "2-digit",
                    }),
                },
                grid: { color: "#edf0ee" },
              },
              y: {
                min: 0.5,
                max: topics.length + 0.5,
                ticks: {
                  stepSize: 1,
                  callback: (value) => (topics[value - 1] || "").slice(0, 24),
                },
                grid: { color: "#f0f2f1" },
              },
            },
          }}
        />
      </div>
      <div className="timeline-legend">
        {topics.map((topic) => (
          <span key={topic}>
            <i style={{ background: colors[topic] }} />
            {topic}
          </span>
        ))}
      </div>
    </section>
  );
}

function PaperReader({ paper, tab, setTab, saved, onSave, onClose, color }) {
  const [provider, setProvider] = useState("mlx_base");
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [preparing, setPreparing] = useState(false);
  const [documentInfo, setDocumentInfo] = useState(null);
  const panel = useRef(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    const previous = document.activeElement;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    panel.current?.focus();
    const onKey = (event) => {
      if (event.key === "Escape") closeRef.current();
      if (event.key === "Tab") {
        const elements = panel.current?.querySelectorAll(
          "button:not([disabled]), input, select, textarea, a[href], summary",
        );
        if (!elements?.length) return;
        if (
          event.shiftKey &&
          (document.activeElement === elements[0] ||
            document.activeElement === panel.current)
        ) {
          event.preventDefault();
          elements[elements.length - 1].focus();
        } else if (
          !event.shiftKey &&
          document.activeElement === elements[elements.length - 1]
        ) {
          event.preventDefault();
          elements[0].focus();
        }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = previousOverflow;
      previous?.focus();
    };
  }, []);
  async function prepare() {
    setPreparing(true);
    setError("");
    try {
      setDocumentInfo(await preparePaperRAG(paper.id));
    } catch (err) {
      setError(err.message);
    } finally {
      setPreparing(false);
    }
  }
  async function ask(event) {
    event.preventDefault();
    if (!question.trim() || busy) return;
    const text = question.trim();
    setQuestion("");
    setBusy(true);
    setError("");
    setMessages((current) => [...current, { role: "user", text }]);
    try {
      const result = await askPaperQuestion(paper.id, text, provider);
      setMessages((current) => [
        ...current,
        { role: "assistant", text: result.answer, ...result },
      ]);
      setDocumentInfo((current) => ({
        ...current,
        status: result.document_status,
      }));
    } catch (err) {
      setError(err.message);
      setQuestion(text);
    } finally {
      setBusy(false);
    }
  }
  return (
    <aside
      className="paper-reader"
      role="dialog"
      aria-modal="true"
      aria-labelledby="reader-title"
      tabIndex="-1"
      ref={panel}
    >
      <header className="reader-toolbar">
        <span>
          <FiBookOpen />
          PAPER WORKSPACE
        </span>
        <div>
          <button
            className={`icon-button ${saved ? "saved" : ""}`}
            aria-label={saved ? "Unsave selected paper" : "Save selected paper"}
            title="Save paper"
            onClick={onSave}
          >
            <FiBookmark />
          </button>
          {safeUrl(paper.url) && (
            <a
              className="icon-button"
              title="Open original paper"
              aria-label="Open original paper"
              href={paper.url}
              target="_blank"
              rel="noreferrer"
            >
              <FiArrowUpRight />
            </a>
          )}
          <button
            className="icon-button"
            aria-label="Close paper reader"
            onClick={onClose}
          >
            <FiX />
          </button>
        </div>
      </header>
      <div className="reader-intro">
        <span className="reader-topic" style={{ color }}>
          <i style={{ background: color }} />
          {topicOf(paper)}
        </span>
        <h2 id="reader-title">{paper.title}</h2>
        <p>{String(paper.authors || "").replaceAll(";", ",")}</p>
        <span className="reader-date">
          {displayDate(paper)}
          <span>·</span>arXiv
        </span>
      </div>
      <div className="reader-tabs" role="tablist" aria-label="Paper views">
        <button
          role="tab"
          aria-selected={tab === "abstract"}
          className={tab === "abstract" ? "active" : ""}
          onClick={() => setTab("abstract")}
        >
          <FiFileText />
          Abstract
        </button>
        <button
          role="tab"
          aria-selected={tab === "chat"}
          className={tab === "chat" ? "active" : ""}
          onClick={() => setTab("chat")}
        >
          <FiMessageSquare />
          Ask this paper<span className="new-badge">AI</span>
        </button>
      </div>
      {tab === "abstract" ? (
        <div className="reader-abstract">
          <div className="eyebrow">ABSTRACT</div>
          <p>{paper.abstract || "No abstract available."}</p>
          {wordsOf(paper).length > 0 && (
            <>
              <h3>Research keywords</h3>
              <div className="reader-keywords">
                {wordsOf(paper).map((word) => (
                  <span key={word}>{word}</span>
                ))}
              </div>
            </>
          )}
          <button className="primary-button" onClick={() => setTab("chat")}>
            <FiMessageSquare />
            Ask about this paper
            <FiArrowRight />
          </button>
        </div>
      ) : (
        <div className="reader-chat">
          <label className="model-select">
            Answer model
            <select
              aria-label="Paper answer model"
              value={provider}
              disabled={busy}
              onChange={(event) => setProvider(event.target.value)}
            >
              {MODELS.map(([id, label]) => (
                <option key={id} value={id}>
                  {label}
                  {id === "mlx_lora" ? " · experimental" : ""}
                </option>
              ))}
            </select>
          </label>
          <div className="document-status">
            <FiFileText />
            <span>
              {documentInfo
                ? documentInfo.status === "ready"
                  ? "Full PDF indexed"
                  : "Abstract only · full PDF unavailable"
                : "PDF not yet prepared"}
            </span>
            <button disabled={preparing || busy} onClick={prepare}>
              {preparing
                ? "Preparing…"
                : documentInfo
                  ? "Check cache"
                  : "Prepare PDF"}
            </button>
          </div>
          {!messages.length && (
            <div className="chat-empty">
              <div className="chat-symbol">
                <FiMessageSquare />
              </div>
              <h3>A closer read starts here.</h3>
              <div className="question-suggestions">
                {[
                  "What is the main contribution?",
                  "Explain the method in simple terms.",
                  "What limitations does the paper report?",
                ].map((text) => (
                  <button key={text} onClick={() => setQuestion(text)}>
                    {text}
                    <FiArrowUpRight />
                  </button>
                ))}
              </div>
            </div>
          )}
          <div className="chat-messages" aria-live="polite">
            {messages.map((message, index) => (
              <div key={index} className={`chat-message ${message.role}`}>
                <div className="message-heading">
                  {message.role === "user" ? "YOU" : "RESEARCH ASSISTANT"}
                  {message.model_source && (
                    <span>{message.model_source.replaceAll("_", " ")}</span>
                  )}
                </div>
                <p>{message.text}</p>
                {message.citation_warning && (
                  <div className="citation-warning">
                    {message.citation_warning}
                  </div>
                )}
                {message.document_status === "abstract_only" && (
                  <div className="citation-warning">
                    This answer uses the abstract, not the full PDF.
                  </div>
                )}
                <Evidence citations={message.citations} />
              </div>
            ))}
            {busy && (
              <div className="chat-thinking">
                <FiLoader className="spin" />
                Reading the selected paper…
              </div>
            )}
          </div>
          {error && (
            <div className="workspace-alert" role="alert">
              {error}
            </div>
          )}
          <form className="chat-composer" onSubmit={ask}>
            <textarea
              aria-label="Question about selected paper"
              placeholder="Ask a question about this paper…"
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              rows="2"
            />
            <div>
              <span>Selected-paper evidence only</span>
              <button
                className="icon-button send-button"
                type="submit"
                title="Send question"
                aria-label="Send question"
                disabled={busy || !question.trim()}
              >
                <FiSend />
              </button>
            </div>
          </form>
        </div>
      )}
    </aside>
  );
}

function Evidence({ citations = [] }) {
  return (
    citations.length > 0 && (
      <div className="answer-evidence">
        <div className="eyebrow">SOURCE PASSAGES</div>
        {citations.map((citation) => (
          <details key={citation.id}>
            <summary>
              <span>[{citation.id}]</span>
              {citation.page
                ? `Page ${citation.page}`
                : citation.title || "Evidence passage"}
              <FiChevronDown />
            </summary>
            <p>{citation.passage || citation.preview || citation.text}</p>
            {safeUrl(citation.url) && (
              <a href={citation.url} target="_blank" rel="noreferrer">
                Open source{citation.page ? ` · page ${citation.page}` : ""}
                <FiArrowUpRight />
              </a>
            )}
          </details>
        ))}
      </div>
    )
  );
}

function CorpusAssistant({ paperIds, total, onRefine }) {
  const [question, setQuestion] = useState("");
  const [provider, setProvider] = useState("mlx_base");
  const [comparison, setComparison] = useState(false);
  const [action, setAction] = useState("refine");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  async function ask(event) {
    event.preventDefault();
    if (!question.trim() || busy) return;
    setBusy(true);
    setError("");
    try {
      const response = await workspaceRequest(action, { question: question.trim(), comparison, provider, paper_ids: paperIds });
      setResult(response);
      if (action === "refine") onRefine(response, question.trim());
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="corpus-assistant">
      <div className="assistant-icon">
        <FiMessageSquare />
      </div>
      <div className="eyebrow">RESEARCH INTELLIGENCE</div>
      <h2>Bring the bigger picture into focus.</h2>
      <p>{paperIds.length} selected · {total} in this collection</p>
      <form onSubmit={ask}>
        <textarea
          aria-label="Research question"
          rows="3"
          placeholder="What do these papers say about…"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
        />
        <div className="corpus-controls">
          <select aria-label="Research action" value={action} onChange={(event) => setAction(event.target.value)}>
            <option value="refine">Filter current collection</option>
            <option value="ask">Ask selected papers</option>
          </select>
          <label>
            <input
              type="checkbox"
              checked={comparison}
              onChange={(event) => setComparison(event.target.checked)}
            />
            Compare methods and findings
          </label>
          <select
            aria-label="Corpus answer model"
            value={provider}
            onChange={(event) => setProvider(event.target.value)}
          >
            <option value="mlx_base">Qwen base</option>
            <option value="mlx_lora">Qwen + Research LoRA</option>
            <option value="ollama">Llama · Ollama</option>
            <option value="bedrock">Amazon Bedrock</option>
          </select>
          <button
            className="primary-button"
            disabled={busy || !question.trim()}
          >
            {busy ? <FiLoader className="spin" /> : <FiSend />}
            {busy ? "Analyzing…" : action === "refine" ? "Filter papers" : "Ask research"}
          </button>
        </div>
      </form>
      {error && (
        <div className="workspace-alert" role="alert">
          {error}
        </div>
      )}
      {result && (
        <div className="corpus-result">
          <div className="message-heading">
            RESEARCH ASSISTANT<span>{result.model_source}</span>
          </div>
          <p>{result.answer}</p>
          {result.citation_warning && <p role="status">{result.citation_warning}</p>}
          <Evidence citations={result.citations} />
        </div>
      )}
    </section>
  );
}
