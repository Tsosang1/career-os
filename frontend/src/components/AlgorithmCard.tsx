'use client';

import { useEffect, useState } from 'react';

type Prefs = {
  see_more_topics: string[];
  see_less_topics: string[];
  suggested_topics: string[];
  ai_summary: string;
};

const INITIAL_PREFS: Prefs = {
  see_more_topics: ['Software', 'Developer', 'Data', 'AI', 'Junior', 'Python', 'Full-Stack', 'Graduate'],
  see_less_topics: ['Senior', 'Principal', 'Manager'],
  suggested_topics: [],
  ai_summary: 'Loading your recent application trends...',
};

export default function AlgorithmCard({ apiUrl, userId }: { apiUrl: string; userId: string }) {
  const [prefs, setPrefs] = useState<Prefs>(INITIAL_PREFS);
  const [moreInput, setMoreInput] = useState('');
  const [lessInput, setLessInput] = useState('');
  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    fetch(`${apiUrl}/preferences?user_id=${encodeURIComponent(userId)}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (data) setPrefs(data);
      })
      .catch(() => {
        // Keep defaults visible while backend wakes from cold start
      });
  }, [apiUrl, userId]);

  const savePrefs = async (nextMore: string[], nextLess: string[]) => {
    setSaving(true);
    setErrorMsg(null);
    try {
      const res = await fetch(`${apiUrl}/preferences`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          user_id: userId,
          see_more_topics: nextMore,
          see_less_topics: nextLess,
        }),
      });
      if (!res.ok) throw new Error(`Save failed (${res.status})`);
      setPrefs(await res.json());
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to save preferences');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6 space-y-6">
      <div>
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-bold text-white">Your Algorithm</h2>
          {saving && <span className="text-xs text-cyan-400">Saving...</span>}
        </div>
        <p className="mt-2 text-base font-medium text-slate-200">{prefs.ai_summary}</p>
        <p className="mt-1 text-xs text-slate-400">
          Updates your Pipeline lead matches immediately and guides the AI parser on your next Gmail sync.
        </p>
        {errorMsg && (
          <p className="mt-2 text-xs text-rose-400">{errorMsg}</p>
        )}
      </div>

      {/* What you want to see more of */}
      <div>
        <h3 className="text-sm font-semibold text-white">What you want to see more of</h3>
        <div className="mt-3 flex flex-wrap gap-2">
          {prefs.see_more_topics.map((topic) => (
            <span
              key={topic}
              className="inline-flex items-center gap-1.5 rounded-full border border-cyan-500/40 bg-cyan-500/10 px-3 py-1 text-xs font-medium text-cyan-200"
            >
              {topic}
              <button
                type="button"
                onClick={() =>
                  savePrefs(
                    prefs.see_more_topics.filter((t) => t !== topic),
                    prefs.see_less_topics
                  )
                }
                className="text-cyan-400 hover:text-white"
              >
                ×
              </button>
            </span>
          ))}

          {/* AI-suggested "+" pills */}
          {prefs.suggested_topics.map((topic) => (
            <button
              key={topic}
              type="button"
              onClick={() => savePrefs([...prefs.see_more_topics, topic], prefs.see_less_topics)}
              className="inline-flex items-center gap-1 rounded-full border border-dashed border-slate-600 bg-slate-800/70 px-3 py-1 text-xs text-slate-300 hover:border-cyan-400 hover:text-white"
            >
              <span>+</span> {topic}
            </button>
          ))}
        </div>

        <form
          className="mt-3 flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (!moreInput.trim()) return;
            savePrefs([...prefs.see_more_topics, moreInput.trim()], prefs.see_less_topics);
            setMoreInput('');
          }}
        >
          <input
            value={moreInput}
            onChange={(e) => setMoreInput(e.target.value)}
            placeholder="+ Add role, skill, or location (e.g. FastAPI, Centurion)"
            className="w-full max-w-sm rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white placeholder-slate-500 focus:border-cyan-500 focus:outline-none"
          />
          <button
            type="submit"
            className="rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500"
          >
            Add
          </button>
        </form>
      </div>

      {/* What you want to see less of */}
      <div>
        <h3 className="text-sm font-semibold text-white">What you want to see less of</h3>
        <div className="mt-3 flex flex-wrap gap-2">
          {prefs.see_less_topics.map((topic) => (
            <span
              key={topic}
              className="inline-flex items-center gap-1.5 rounded-full border border-rose-500/40 bg-rose-500/10 px-3 py-1 text-xs font-medium text-rose-200"
            >
              {topic}
              <button
                type="button"
                onClick={() =>
                  savePrefs(
                    prefs.see_more_topics,
                    prefs.see_less_topics.filter((t) => t !== topic)
                  )
                }
                className="text-rose-400 hover:text-white"
              >
                ×
              </button>
            </span>
          ))}
        </div>

        <form
          className="mt-3 flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (!lessInput.trim()) return;
            savePrefs(prefs.see_more_topics, [...prefs.see_less_topics, lessInput.trim()]);
            setLessInput('');
          }}
        >
          <input
            value={lessInput}
            onChange={(e) => setLessInput(e.target.value)}
            placeholder="+ Add exclusion (e.g. Senior, Sales, University admin)"
            className="w-full max-w-sm rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white placeholder-slate-500 focus:border-rose-500 focus:outline-none"
          />
          <button
            type="submit"
            className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-700"
          >
            Add
          </button>
        </form>
      </div>
    </div>
  );
}
