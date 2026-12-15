/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
import { useParams } from "next/navigation";
import useSWR, { mutate as globalMutate } from "swr";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { Field } from "@makeplane/propel/components/field";
import { Input, InputGroup } from "@makeplane/propel/components/input";
import { setToast } from "@plane/blocks/toast";
import type { TQuizBlockHandlerProps } from "@plane/editor";
import { useTranslation } from "@plane/i18n";
import { ApiError } from "@plane/services";
import { renderFormattedDate } from "@plane/utils";
// components
import { usePageApproval } from "@/components/pages/approval/use-page-approval";
// services
import { PageQuizService } from "@/services/page";
import type { TPageQuizState } from "@/services/page";
// store
import type { TPageInstance } from "@/store/pages/base-page";
import {
  blockedMessageKey,
  effectivePassMark,
  isCurrent,
  parsePassMark,
  questionNumbers,
  quizErrorCode,
  quizPanelContext,
  quizStateKey,
  quizStatusKey,
  readerMessage,
} from "@/store/pages/page-quiz";
import type { TQuizPanelContext } from "@/store/pages/page-quiz";
// local imports
import { PageQuizKeyPanel } from "./key-panel";
import { PageQuizResults } from "./results";
import { PageQuizTakeDialog } from "./take-dialog";

const service = new PageQuizService();

export type TPageQuizBlockProps = TQuizBlockHandlerProps & {
  page: Pick<TPageInstance, "approval" | "id" | "project_ids">;
  /** The version on screen when it is the version in force; attempts are recorded against it. */
  versionId?: string;
};

const formatDate = (date: string) => renderFormattedDate(date) ?? date;

/** The pass mark, typed by the author into the block. It is content, so it goes through approval. */
function PassMarkField(props: {
  passMark: number | undefined;
  total: number;
  onChange: (value: number | null) => void;
}) {
  const { passMark, total, onChange } = props;
  const { t } = useTranslation();
  const [value, setValue] = useState(passMark === undefined ? "" : String(passMark));
  const invalid = parsePassMark(value, total) === undefined;

  return (
    <label className="flex items-center gap-2 text-13 text-secondary">
      <span>{t("page_quiz_block.pass_mark")}</span>
      <span className="w-20">
        <Field invalid={invalid}>
          <InputGroup size="md">
            <Input
              size="md"
              type="number"
              min={0}
              max={total}
              value={value}
              placeholder={String(total)}
              aria-label={t("page_quiz_block.pass_mark")}
              onChange={(event) => {
                setValue(event.target.value);
                const parsed = parsePassMark(event.target.value, total);
                if (parsed !== undefined) onChange(parsed);
              }}
            />
          </InputGroup>
        </Field>
      </span>
      <span>{t("page_quiz_block.pass_mark_of", { total })}</span>
    </label>
  );
}

type TReaderProps = {
  state: TPageQuizState;
  context: TQuizPanelContext;
  questions: TPageQuizBlockProps["questions"];
  onConfirm: () => void;
  onTake: () => void;
  onViewInForce: () => void;
  isSubmitting: boolean;
};

/** The reader's own standing and what they can do next. */
function ReaderSection(props: TReaderProps) {
  const { state, context, questions, onConfirm, onTake, onViewInForce, isSubmitting } = props;
  const { t } = useTranslation();
  const message = readerMessage(state, formatDate);
  const last = state.my_last_attempt;
  const wrong = last && !last.passed && !isCurrent(state) ? questionNumbers(questions, last.wrong) : [];
  const isQuiz = state.kind === "quiz";

  let action: React.ReactNode = null;
  if (context === "preview") {
    action = (
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="primary"
          size="sm"
          stretch="auto"
          disabled
          label={isQuiz ? t("page_quiz_block.take") : t("page_quiz_block.confirm")}
        />
        <span className="text-12 text-tertiary">{t("page_quiz_block.preview")}</span>
        <Button
          variant="ghost"
          size="sm"
          stretch="auto"
          label={t("page_quiz_block.view_in_force")}
          onClick={onViewInForce}
        />
      </div>
    );
  } else if (!state.can_take) {
    action = <p className="text-12 text-tertiary">{t(blockedMessageKey(state.take_blocked_reason))}</p>;
  } else if (isQuiz) {
    action = (
      <Button
        variant={isCurrent(state) ? "secondary" : "primary"}
        size="sm"
        stretch="auto"
        label={isCurrent(state) || last ? t("page_quiz_block.take_again") : t("page_quiz_block.take")}
        onClick={onTake}
      />
    );
  } else if (!isCurrent(state)) {
    action = (
      <Button
        variant="primary"
        size="sm"
        stretch="auto"
        loading={isSubmitting}
        label={t("page_quiz_block.confirm")}
        onClick={onConfirm}
      />
    );
  }

  return (
    <div className="space-y-2">
      {message && (
        <p className={isCurrent(state) ? "text-13 text-secondary" : "text-13 font-medium text-primary"}>
          {t(message.key, message.params)}
        </p>
      )}
      {wrong.length > 0 && (
        <p className="text-13 text-secondary">
          {t("page_quiz_block.reader.wrong_questions", { count: wrong.length, numbers: wrong.join(", ") })}
        </p>
      )}
      {action}
    </div>
  );
}

/**
 * The panel under an acknowledgement or quiz block: confirm or take the quiz, the reader's result,
 * and for quiz managers the answer key, the expected people and everyone's results.
 */
export const PageQuizBlock = observer(function PageQuizBlock(props: TPageQuizBlockProps) {
  const { blockId, kind, passMark, questions, editable, setPassMark, addQuestion, page, versionId } = props;
  const { workspaceSlug } = useParams();
  const { t } = useTranslation();
  const approval = usePageApproval(page);
  // states
  const [isTaking, setIsTaking] = useState(false);
  const [isKeyOpen, setIsKeyOpen] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  // derived values
  const slug = workspaceSlug?.toString();
  const projectId = page.project_ids?.[0];
  const pageId = page.id;
  const ids = slug && projectId && pageId && blockId ? { slug, projectId, pageId, blockId } : undefined;
  const isApprovalKnown = !!versionId || !!approval.status || approval.loadFailed;
  const context = quizPanelContext(approval.isEnabled, versionId);
  const total = questions.length;

  // A block only in the live document is refused until the live server stores the page. That
  // comes back as null rather than an error, since SWR stops refreshing on an error, and is asked
  // again every few seconds until the block is there.
  const { data, error, mutate } = useSWR<TPageQuizState | null, unknown>(
    ids ? quizStateKey(ids.pageId, ids.blockId) : null,
    ids
      ? () =>
          service.getState(ids.slug, ids.projectId, ids.pageId, ids.blockId).catch((fetchError: unknown) => {
            if (quizErrorCode(fetchError) === "NOT_A_QUIZ_BLOCK") return null;
            throw fetchError;
          })
      : null,
    { revalidateOnFocus: false, refreshInterval: (latest) => (latest === null ? 5000 : 0) }
  );
  const state = data ?? undefined;
  // With approvals off, or nothing approved yet, readers take the draft itself.
  const hasVersionInForce = approval.isEnabled && !!(versionId ?? state?.version_id);

  // a new attempt changes the reader's state and, for managers, everyone's results
  const refresh = async () => {
    if (!ids) return;
    await Promise.all([mutate(), globalMutate(quizStatusKey(ids.pageId, ids.blockId))]);
  };

  const handleConfirm = async () => {
    if (!ids) return;
    setIsSubmitting(true);
    try {
      await service.submitAttempt(ids.slug, ids.projectId, ids.pageId, ids.blockId, {
        versionId: versionId ?? state?.version_id ?? null,
        answers: {},
      });
      setToast({ type: "success", title: t("page_quiz_block.confirmed_toast") });
      await refresh();
    } catch (submitError) {
      setToast({
        type: "error",
        title: t("page_quiz_block.submit_failed"),
        message: submitError instanceof ApiError ? submitError.error : undefined,
      });
    } finally {
      setIsSubmitting(false);
    }
  };

  const isNotSaved = data === null;
  const heading =
    kind === "quiz"
      ? t("page_quiz_block.quiz_heading", { passMark: effectivePassMark(passMark, total), total })
      : t("page_quiz_block.acknowledgement_heading");

  return (
    <div className="space-y-3 text-13">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-12 font-medium tracking-wide text-tertiary uppercase">{heading}</span>
        {state?.can_manage && ids && (
          <Button
            variant="ghost"
            size="sm"
            stretch="auto"
            label={kind === "quiz" ? t("page_quiz_block.manage.key") : t("page_quiz_block.manage.people")}
            onClick={() => setIsKeyOpen(true)}
          />
        )}
      </div>
      {editable && (
        <div className="flex flex-wrap items-center gap-3">
          {kind === "quiz" && (
            // remounted when the attribute changes elsewhere, e.g. by a collaborator
            <PassMarkField key={passMark ?? "none"} passMark={passMark} total={total} onChange={setPassMark} />
          )}
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            label={t("page_quiz_block.add_question")}
            onClick={addQuestion}
          />
        </div>
      )}
      {!ids || isNotSaved ? (
        <p className="text-12 text-tertiary">{t("page_quiz_block.not_saved")}</p>
      ) : error ? (
        <p className="text-12 text-tertiary">{t("page_quiz_block.error")}</p>
      ) : !state || !isApprovalKnown ? (
        <p className="text-12 text-tertiary">{t("page_quiz_block.loading")}</p>
      ) : (
        <>
          <ReaderSection
            state={state}
            context={context}
            questions={questions}
            isSubmitting={isSubmitting}
            onConfirm={() => void handleConfirm()}
            onTake={() => setIsTaking(true)}
            onViewInForce={() => approval.setViewMode("approved")}
          />
          {state.can_manage && (hasVersionInForce || !approval.isEnabled) && state.key_complete === false && (
            <p className="text-12 text-warning-primary">{t("page_quiz_block.manage.key_incomplete")}</p>
          )}
          {state.can_manage && (
            <PageQuizResults
              workspaceSlug={ids.slug}
              projectId={ids.projectId}
              pageId={ids.pageId}
              blockId={ids.blockId}
              kind={state.kind}
            />
          )}
        </>
      )}
      {ids && state && (
        <PageQuizTakeDialog
          isOpen={isTaking}
          onClose={() => setIsTaking(false)}
          onSubmitted={() => void refresh()}
          workspaceSlug={ids.slug}
          projectId={ids.projectId}
          pageId={ids.pageId}
          blockId={ids.blockId}
          versionId={versionId ?? state.version_id}
          questions={questions}
        />
      )}
      {ids && state?.can_manage && (
        <PageQuizKeyPanel
          isOpen={isKeyOpen}
          onClose={() => setIsKeyOpen(false)}
          onSaved={() => void mutate()}
          workspaceSlug={ids.slug}
          projectId={ids.projectId}
          pageId={ids.pageId}
          blockId={ids.blockId}
          kind={kind}
          questions={questions}
          hasVersionInForce={hasVersionInForce}
        />
      )}
    </div>
  );
});
