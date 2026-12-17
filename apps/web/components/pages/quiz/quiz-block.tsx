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
import type { TQuizBlockHandlerProps, TQuizBlockKind } from "@plane/editor";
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

type TReaderActionProps = Omit<TReaderProps, "questions">;

/** What the reader can do next: a disabled preview, the reason they cannot, take, or confirm. */
function ReaderAction(props: TReaderActionProps) {
  const { state, context, onConfirm, onTake, onViewInForce, isSubmitting } = props;
  const { t } = useTranslation();
  const isQuiz = state.kind === "quiz";

  if (context === "preview") {
    return (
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
  }
  if (!state.can_take) {
    return <p className="text-12 text-tertiary">{t(blockedMessageKey(state.take_blocked_reason))}</p>;
  }
  if (isQuiz) {
    const hasTried = isCurrent(state) || !!state.my_last_attempt;
    return (
      <Button
        variant={isCurrent(state) ? "secondary" : "primary"}
        size="sm"
        stretch="auto"
        label={hasTried ? t("page_quiz_block.take_again") : t("page_quiz_block.take")}
        onClick={onTake}
      />
    );
  }
  if (isCurrent(state)) return null;
  return (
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

/** The reader's own standing and what they can do next. */
function ReaderSection(props: TReaderProps) {
  const { state, questions, ...actionProps } = props;
  const { t } = useTranslation();
  const message = readerMessage(state, formatDate);
  const last = state.my_last_attempt;
  const wrong = last && !last.passed && !isCurrent(state) ? questionNumbers(questions, last.wrong) : [];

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
      <ReaderAction state={state} {...actionProps} />
    </div>
  );
}

/** The author's controls while editing: the pass mark of a quiz, and another question. */
function AuthorControls(
  props: Pick<TPageQuizBlockProps, "kind" | "passMark" | "setPassMark" | "addQuestion"> & {
    total: number;
  }
) {
  const { kind, passMark, total, setPassMark, addQuestion } = props;
  const { t } = useTranslation();
  return (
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
  );
}

type TBlockIds = { slug: string; projectId: string; pageId: string; blockId: string };

/** For quiz managers: whether the key covers what readers take, and everyone's results. */
function ManagerSection(props: { ids: TBlockIds; state: TPageQuizState; showKeyWarning: boolean }) {
  const { ids, state, showKeyWarning } = props;
  const { t } = useTranslation();
  return (
    <>
      {showKeyWarning && state.key_complete === false && (
        <p className="text-12 text-warning-primary">{t("page_quiz_block.manage.key_incomplete")}</p>
      )}
      <PageQuizResults
        workspaceSlug={ids.slug}
        projectId={ids.projectId}
        pageId={ids.pageId}
        blockId={ids.blockId}
        kind={state.kind}
      />
    </>
  );
}

/** Why the panel cannot show the reader's state yet, or undefined once it can. */
function panelPendingKey(args: { hasIds: boolean; isNotSaved: boolean; error: unknown; isApprovalKnown: boolean }) {
  if (!args.hasIds || args.isNotSaved) return "page_quiz_block.not_saved";
  if (args.error) return "page_quiz_block.error";
  if (!args.isApprovalKnown) return "page_quiz_block.loading";
  return undefined;
}

/**
 * The reader's state of a block. A block only in the live document is refused until the live
 * server stores the page; that comes back as null rather than an error, since SWR stops refreshing
 * on an error, and is asked again every few seconds until the block is there.
 */
function useQuizState(ids: TBlockIds | undefined) {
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
  // a new attempt changes the reader's state and, for managers, everyone's results
  const refresh = async () => {
    if (!ids) return;
    await Promise.all([mutate(), globalMutate(quizStatusKey(ids.pageId, ids.blockId))]);
  };
  return { data, error, mutate, refresh };
}

/** Records the reader's confirmation of an acknowledgement against the version they read. */
function useConfirm(ids: TBlockIds, versionId: string | null | undefined, onDone: () => Promise<void>) {
  const { t } = useTranslation();
  const [isSubmitting, setIsSubmitting] = useState(false);
  const confirm = async () => {
    if (!ids) return;
    setIsSubmitting(true);
    try {
      await service.submitAttempt(ids.slug, ids.projectId, ids.pageId, ids.blockId, {
        versionId: versionId ?? null,
        answers: {},
      });
      setToast({ type: "success", title: t("page_quiz_block.confirmed_toast") });
      await onDone();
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
  return { confirm, isSubmitting };
}

/** The block's kind and pass mark, and for managers the way into the key and the expected people. */
function PanelHeader(props: { kind: TQuizBlockKind; heading: string; canManage: boolean; onManage: () => void }) {
  const { kind, heading, canManage, onManage } = props;
  const { t } = useTranslation();
  return (
    <div className="flex flex-wrap items-center justify-between gap-2">
      <span className="text-12 font-medium tracking-wide text-tertiary uppercase">{heading}</span>
      {canManage && (
        <Button
          variant="ghost"
          size="sm"
          stretch="auto"
          label={kind === "quiz" ? t("page_quiz_block.manage.key") : t("page_quiz_block.manage.people")}
          onClick={onManage}
        />
      )}
    </div>
  );
}

type TLoadedPanelProps = Pick<TPageQuizBlockProps, "kind" | "questions" | "versionId"> & {
  ids: TBlockIds;
  state: TPageQuizState;
  approval: ReturnType<typeof usePageApproval>;
  heading: string;
  authorControls: React.ReactNode;
  refresh: () => Promise<void>;
  onKeySaved: () => void;
};

/** The panel once the reader's state is known, with the take dialog and the managers' side panel. */
const LoadedPanel = observer(function LoadedPanel(props: TLoadedPanelProps) {
  const { ids, state, approval, kind, questions, versionId, heading, authorControls, refresh, onKeySaved } = props;
  const [isTaking, setIsTaking] = useState(false);
  const [isKeyOpen, setIsKeyOpen] = useState(false);
  const readerVersionId = versionId ?? state.version_id;
  // With approvals off, or nothing approved yet, readers take the draft itself.
  const hasVersionInForce = approval.isEnabled && !!readerVersionId;
  const { confirm, isSubmitting } = useConfirm(ids, readerVersionId, refresh);

  return (
    <div className="space-y-3 text-13">
      <PanelHeader kind={kind} heading={heading} canManage={state.can_manage} onManage={() => setIsKeyOpen(true)} />
      {authorControls}
      <ReaderSection
        state={state}
        context={quizPanelContext(approval.isEnabled, versionId)}
        questions={questions}
        isSubmitting={isSubmitting}
        onConfirm={() => void confirm()}
        onTake={() => setIsTaking(true)}
        onViewInForce={() => approval.setViewMode("approved")}
      />
      {state.can_manage && (
        <>
          <ManagerSection
            ids={ids}
            state={state}
            // with approvals on and nothing in force yet, readers take nothing the key could miss
            showKeyWarning={hasVersionInForce || !approval.isEnabled}
          />
          <PageQuizKeyPanel
            isOpen={isKeyOpen}
            onClose={() => setIsKeyOpen(false)}
            onSaved={onKeySaved}
            workspaceSlug={ids.slug}
            projectId={ids.projectId}
            pageId={ids.pageId}
            blockId={ids.blockId}
            kind={kind}
            questions={questions}
            hasVersionInForce={hasVersionInForce}
          />
        </>
      )}
      <PageQuizTakeDialog
        isOpen={isTaking}
        onClose={() => setIsTaking(false)}
        onSubmitted={() => void refresh()}
        workspaceSlug={ids.slug}
        projectId={ids.projectId}
        pageId={ids.pageId}
        blockId={ids.blockId}
        versionId={readerVersionId}
        questions={questions}
      />
    </div>
  );
});

/** The ids the quiz endpoints need, once the block has an id and the page a project. */
function blockIds(workspaceSlug: unknown, page: TPageQuizBlockProps["page"], blockId: string | null) {
  const slug = typeof workspaceSlug === "string" ? workspaceSlug : undefined;
  const projectId = page.project_ids?.[0];
  if (!slug || !projectId || !page.id || !blockId) return undefined;
  return { slug, projectId, pageId: page.id, blockId };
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
  const ids = blockIds(workspaceSlug, page, blockId);
  const total = questions.length;
  const { data, error, mutate, refresh } = useQuizState(ids);
  const isApprovalKnown = !!versionId || !!approval.status || approval.loadFailed;
  const pendingKey = panelPendingKey({ hasIds: !!ids, isNotSaved: data === null, error, isApprovalKnown });
  const heading =
    kind === "quiz"
      ? t("page_quiz_block.quiz_heading", { passMark: effectivePassMark(passMark, total), total })
      : t("page_quiz_block.acknowledgement_heading");
  const authorControls = editable ? (
    <AuthorControls kind={kind} passMark={passMark} total={total} setPassMark={setPassMark} addQuestion={addQuestion} />
  ) : null;

  if (pendingKey || !ids || !data) {
    return (
      <div className="space-y-3 text-13">
        <PanelHeader kind={kind} heading={heading} canManage={false} onManage={() => undefined} />
        {authorControls}
        <p className="text-12 text-tertiary">{t(pendingKey ?? "page_quiz_block.loading")}</p>
      </div>
    );
  }
  return (
    <LoadedPanel
      ids={ids}
      state={data}
      approval={approval}
      kind={kind}
      questions={questions}
      versionId={versionId}
      heading={heading}
      authorControls={authorControls}
      refresh={refresh}
      onKeySaved={() => void mutate()}
    />
  );
});
