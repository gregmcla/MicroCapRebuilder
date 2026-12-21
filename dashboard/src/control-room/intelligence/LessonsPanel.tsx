import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { crApi } from "../lib/api";

import { STATUS_LABEL, lessonAction, lessonFacts, mergeLessons, reachCount } from "./lessons";

const SHOWN_AT_FIRST = 8;

/** Learning view. Nothing reaches the PM until the operator approves that lesson. */
export default function LessonsPanel({ pid }: { pid: string }) {
  const queryClient = useQueryClient();
  const [showAll, setShowAll] = useState(false);
  const view = useQuery({
    queryKey: ["cr", "lessons", pid],
    queryFn: () => crApi.lessons(pid),
    meta: { silentError: true },
  });
  const decide = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: "approve" | "demote" }) =>
      crApi.decideLesson(pid, id, decision),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["cr", "lessons", pid] }),
  });
  const lessons = useMemo(() => mergeLessons(view.data?.lessons ?? []), [view.data]);
  const shown = showAll ? lessons : lessons.slice(0, SHOWN_AT_FIRST);
  const reach = reachCount(lessons);

  return (
    <section className="intel-panel lessons-panel" aria-label="Lessons">
      <div className="lessons-head">
        <h3>Lessons</h3>
        {view.data ? (
          <span>
            {view.data.memory_enabled
              ? `${reach} Of ${lessons.length} Reach The PM`
              : `${lessons.length} ${lessons.length === 1 ? "Lesson" : "Lessons"}`}
          </span>
        ) : null}
      </div>
      {view.data && !view.data.memory_enabled ? (
        <p className="lessons-note">Memory is off for this desk, so no lesson reaches the PM, approved or not.</p>
      ) : null}
      {decide.isError ? <p className="lessons-error">{(decide.error as Error).message}</p> : null}
      {view.isLoading ? <div className="lessons-empty">Reading the lessons…</div> : null}
      {view.isError ? <div className="lessons-empty">Lessons could not be loaded.</div> : null}
      {view.data && lessons.length === 0 ? (
        <div className="lessons-empty">No lessons yet. The model writes them after trades on this desk.</div>
      ) : null}
      {shown.map((lesson) => {
        const action = lessonAction(lesson);
        return (
          <article key={lesson.id} className="lesson-row">
            <div>
              <p>{lesson.claim}</p>
              <div className="lesson-meta">
                <span className={`lesson-status ${lesson.status}`}>{STATUS_LABEL[lesson.status]}</span>
                {lessonFacts(lesson).map((fact) => <span key={fact}>{fact}</span>)}
              </div>
            </div>
            {action ? (
              <button
                type="button"
                disabled={decide.isPending}
                onClick={() => decide.mutate({ id: lesson.id, decision: action.decision })}
              >
                {action.label}
              </button>
            ) : null}
          </article>
        );
      })}
      {lessons.length > SHOWN_AT_FIRST ? (
        <button type="button" className="lessons-more" onClick={() => setShowAll((v) => !v)}>
          {showAll ? "Show Fewer" : `Show All ${lessons.length}`}
        </button>
      ) : null}
    </section>
  );
}
