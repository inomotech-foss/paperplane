/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
// plane imports
import { Badge } from "@makeplane/propel/components/badge";
import { Button } from "@makeplane/propel/components/button";
import {
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogHeading,
  DialogMain,
  DialogTitle,
} from "@makeplane/propel/components/dialog";
import { RadioGroupField, RadioGroupFieldOption } from "@makeplane/propel/components/radio-group-field";
import { setToast } from "@plane/blocks/toast";
import type { TQuizBlockQuestion } from "@plane/editor";
import { useTranslation } from "@plane/i18n";
import { ApiError } from "@plane/services";
// services
import { PageQuizService } from "@/services/page";
import type { TPageQuizAnswers, TPageQuizAttempt } from "@/services/page";
// store
import { unansweredCount } from "@/store/pages/page-quiz";

const service = new PageQuizService();

type Props = {
  isOpen: boolean;
  onClose: () => void;
  /** Called after the server recorded an attempt, passed or not. */
  onSubmitted: () => void;
  workspaceSlug: string;
  projectId: string;
  pageId: string;
  blockId: string;
  /** The version the reader read; null lets the server pick the one holding the current body. */
  versionId: string | null;
  questions: TQuizBlockQuestion[];
};

type TFormProps = Omit<Props, "isOpen"> & { onSubmittingChange: (isSubmitting: boolean) => void };

/**
 * One attempt. Mounted fresh for each opening, so the answers start empty. After marking it says
 * which questions were wrong, never which option was right.
 */
const TakeForm = observer(function TakeForm(props: TFormProps) {
  const { onClose, onSubmitted, onSubmittingChange, workspaceSlug, projectId, pageId, blockId, versionId, questions } =
    props;
  const { t } = useTranslation();
  // states
  const [answers, setAnswers] = useState<TPageQuizAnswers>({});
  const [result, setResult] = useState<TPageQuizAttempt | undefined>(undefined);
  const [isSubmitting, setIsSubmitting] = useState(false);
  // derived values
  const unanswered = unansweredCount(questions, answers);
  const wrong = new Set(result?.wrong ?? []);

  const handleSubmit = async () => {
    if (unanswered > 0) return;
    setIsSubmitting(true);
    onSubmittingChange(true);
    try {
      const attempt = await service.submitAttempt(workspaceSlug, projectId, pageId, blockId, { versionId, answers });
      setResult(attempt);
      onSubmitted();
    } catch (error) {
      setToast({
        type: "error",
        title: t("page_quiz_block.submit_failed"),
        message: error instanceof ApiError ? error.error : undefined,
      });
    } finally {
      setIsSubmitting(false);
      onSubmittingChange(false);
    }
  };

  return (
    <form
      className="flex min-h-0 flex-1 flex-col"
      onSubmit={(event) => {
        event.preventDefault();
        void handleSubmit();
      }}
    >
      <DialogMain>
        <DialogHeader>
          <DialogHeading>
            <DialogTitle>{t("page_quiz_block.take")}</DialogTitle>
          </DialogHeading>
        </DialogHeader>
        <DialogBody tabIndex={0}>
          <div className="space-y-4">
            {result && (
              <output
                className={
                  result.passed ? "block text-13 font-medium text-success-primary" : "block text-13 font-medium"
                }
              >
                {result.passed
                  ? t("page_quiz_block.result.passed", { score: result.score ?? 0, total: result.total ?? 0 })
                  : t("page_quiz_block.result.failed", {
                      score: result.score ?? 0,
                      total: result.total ?? 0,
                      passMark: result.pass_mark ?? 0,
                    })}
              </output>
            )}
            {questions.map((question, index) => {
              const label = `${index + 1}. ${question.text || t("page_quiz_block.untitled_question")}`;
              const isWrong = !!question.id && wrong.has(question.id);
              return (
                <div key={question.id ?? index} className="space-y-1">
                  {isWrong && <Badge variant="danger" size="sm" label={t("page_quiz_block.result.wrong")} />}
                  <RadioGroupField
                    label={label}
                    name={question.id ?? `question-${index}`}
                    size="md"
                    density="compact"
                    disabled={!question.id || !!result}
                    value={(question.id && answers[question.id]) || null}
                    onValueChange={(value) => {
                      if (!question.id || typeof value !== "string") return;
                      const id = question.id;
                      setAnswers((current) => ({ ...current, [id]: value }));
                    }}
                  >
                    {question.options.map((option, optionIndex) => (
                      <RadioGroupFieldOption
                        key={option.id ?? optionIndex}
                        value={option.id ?? ""}
                        disabled={!option.id}
                        label={option.text || t("page_quiz_block.untitled_option", { number: optionIndex + 1 })}
                      />
                    ))}
                  </RadioGroupField>
                </div>
              );
            })}
          </div>
        </DialogBody>
      </DialogMain>
      <DialogActions>
        {!result && unanswered > 0 && (
          <span className="mr-auto text-12 text-tertiary">
            {t("page_quiz_block.unanswered", { count: unanswered })}
          </span>
        )}
        <Button variant="secondary" size="md" stretch="auto" onClick={onClose} label={t("close")} />
        {result ? (
          !result.passed && (
            <Button
              variant="primary"
              size="md"
              stretch="auto"
              label={t("page_quiz_block.try_again")}
              onClick={() => {
                setAnswers({});
                setResult(undefined);
              }}
            />
          )
        ) : (
          <Button
            variant="primary"
            size="md"
            stretch="auto"
            type="submit"
            disabled={unanswered > 0}
            loading={isSubmitting}
            label={t("page_quiz_block.submit")}
          />
        )}
      </DialogActions>
    </form>
  );
});

/** Takes the quiz in a dialog, with the questions as they are in the version on screen. */
export const PageQuizTakeDialog = observer(function PageQuizTakeDialog(props: Props) {
  const { isOpen, onClose, ...rest } = props;
  const [isSubmitting, setIsSubmitting] = useState(false);

  return (
    <Dialog
      open={isOpen}
      onOpenChange={(open) => {
        if (!open && !isSubmitting) onClose();
      }}
    >
      <DialogContent size="md">
        {isOpen && <TakeForm {...rest} onClose={onClose} onSubmittingChange={setIsSubmitting} />}
      </DialogContent>
    </Dialog>
  );
});
