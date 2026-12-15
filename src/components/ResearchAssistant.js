import React, { useState } from 'react';
import { askResearchQuestion } from '../services/api';

const ResearchAssistant = () => {
  const [question, setQuestion] = useState('');
  const [comparison, setComparison] = useState(false);
  const [generationProvider, setGenerationProvider] = useState('ollama');
  const [result, setResult] = useState(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (event) => {
    event.preventDefault();
    const cleanQuestion = question.trim();
    if (!cleanQuestion) return;

    setIsLoading(true);
    setError('');
    try {
      setResult(await askResearchQuestion(cleanQuestion, comparison, generationProvider));
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <section className="border-b border-slate-200 bg-white px-6 py-6">
      <div className="mx-auto max-w-5xl">
        <div className="mb-4 flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h2 className="text-xl font-semibold text-slate-900">Research Intelligence</h2>
            <p className="mt-1 text-sm text-slate-600">
              Ask across the indexed paper collection. Answers include retrieved evidence and citations.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-4 text-sm font-medium text-slate-700">
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={comparison}
                onChange={(event) => setComparison(event.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
              />
              Compare papers
            </label>
            <label className="flex items-center gap-2">
              <span className="text-slate-500">Answer model</span>
              <select
                value={generationProvider}
                onChange={(event) => setGenerationProvider(event.target.value)}
                className="rounded-md border border-slate-300 bg-white px-2 py-1 text-sm text-slate-700 focus:border-indigo-500 focus:outline-none"
              >
                <option value="ollama">Base local model</option>
                <option value="mlx_lora">LITE Research LoRA</option>
              </select>
            </label>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="flex flex-col gap-3 sm:flex-row">
          <input
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder="Where do these papers disagree about reducing RAG hallucinations?"
            className="min-w-0 flex-1 rounded-md border border-slate-300 px-4 py-3 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
          />
          <button
            type="submit"
            disabled={isLoading || !question.trim()}
            className="rounded-md bg-indigo-600 px-5 py-3 text-sm font-semibold text-white hover:bg-indigo-500 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {isLoading ? 'Analyzing...' : comparison ? 'Compare' : 'Ask corpus'}
          </button>
        </form>

        {error && <p className="mt-3 text-sm font-medium text-red-600">{error}</p>}

        {result && (
          <div className="mt-6 border-t border-slate-200 pt-5">
            <div className="whitespace-pre-line text-sm leading-7 text-slate-800">
              {result.answer}
            </div>

            {result.citations?.length > 0 && (
              <div className="mt-5">
                <h3 className="text-sm font-semibold text-slate-900">Evidence</h3>
                <div className="mt-2 divide-y divide-slate-200 border-y border-slate-200">
                  {result.citations.map((citation) => (
                    <details key={`${citation.paper_id}-${citation.chunk_index}`} className="py-3">
                      <summary className="cursor-pointer text-sm font-medium text-indigo-700">
                        [{citation.id}] {citation.title}
                      </summary>
                      <p className="mt-2 text-sm leading-6 text-slate-600">{citation.preview}</p>
                      <div className="mt-2 flex flex-wrap gap-3 text-xs text-slate-500">
                        <span>Chunk {citation.chunk_index}</span>
                        <span>Hybrid {citation.hybrid_score.toFixed(3)}</span>
                        {citation.reranker_score !== null && (
                          <span>Reranker {citation.reranker_score.toFixed(3)}</span>
                        )}
                        {citation.url && citation.url !== '#' && (
                          <a
                            href={citation.url}
                            target="_blank"
                            rel="noreferrer"
                            className="font-medium text-indigo-600 hover:text-indigo-500"
                          >
                            Open paper
                          </a>
                        )}
                      </div>
                    </details>
                  ))}
                </div>
              </div>
            )}

            {result.metrics && (
              <p className="mt-4 text-xs text-slate-500">
                Retrieved {result.metrics.candidate_count} candidates from {result.metrics.indexed_chunks} chunks
                {' · '}retrieval {Math.round(result.metrics.retrieval_ms)} ms
                {' · '}reranking {Math.round(result.metrics.rerank_ms)} ms
                {' · '}model {result.model_source}
              </p>
            )}
          </div>
        )}
      </div>
    </section>
  );
};

export default ResearchAssistant;
