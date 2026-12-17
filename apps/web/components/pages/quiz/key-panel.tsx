/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
import useSWR, { mutate as globalMutate } from "swr";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import {
  Drawer,
  DrawerBody,
  DrawerClose,
  DrawerDescription,
  DrawerFooter,
  DrawerHeader,
  DrawerHeaderActions,
  DrawerHeaderContent,
  DrawerPanel,
  DrawerTitle,
} from "@makeplane/propel/components/drawer";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { RadioGroupField, RadioGroupFieldOption } from "@makeplane/propel/components/radio-group-field";
import { CloseOutline } from "@makeplane/propel/icons";
import { setToast } from "@plane/blocks/toast";
import type { TQuizBlockKind, TQuizBlockQuestion } from "@plane/editor";
import { useTranslation } from "@plane/i18n";
import { ApiError } from "@plane/services";
import { renderFormattedDate } from "@plane/utils";
// components
import { MemberSelect } from "@/components/dropdowns/member/member-select";
// hooks
import { useMember } from "@/hooks/store/use-member";
// services
import { PageQuizService } from "@/services/page";
import type { TPageQuizAnswers, TPageQuizKeyState } from "@/services/page";
// store
import {
  mergeKeyAnswers,
  numberQuestions,
  quizKeyKey,
  quizStatusKey,
  uncoveredQuestions,
} from "@/store/pages/page-quiz";

const service = new PageQuizService();

type Props = {
  isOpen: boolean;
  onClose: () => void;
  onSaved: () => void;
  workspaceSlug: string;
  projectId: string;
  pageId: string;
  blockId: string;
  kind: TQuizBlockKind;
  /** The questions as they are on screen: the draft in the editor, or the version in force. */
  questions: TQuizBlockQuestion[];
  /** Whether readers take a version other than the draft; without one both warnings would say the same. */
  hasVersionInForce: boolean;
};

type TFormProps = Omit<Props, "isOpen"> & { keyState: TPageQuizKeyState };

/**
 * The settings form, mounted once the current settings are loaded, so its state starts from them
 * instead of being reset by an effect.
 */
const KeyForm = observer(function KeyForm(props: TFormProps) {
  const { onClose, onSaved, workspaceSlug, projectId, pageId, blockId, kind, questions, hasVersionInForce, keyState } =
    props;
  const { t } = useTranslation();
  const { getUserDetails } = useMember();
  // states
  const [answers, setAnswers] = useState<TPageQuizAnswers>(() => keyState.key?.answers ?? {});
  const [expectedUsers, setExpectedUsers] = useState<string[]>(() => keyState.key?.expected_users ?? []);
  const [isSaving, setIsSaving] = useState(false);
  // derived values
  const uncovered = kind === "quiz" ? uncoveredQuestions(questions, answers) : [];
  const savedBy = keyState.key?.created_by ? getUserDetails(keyState.key.created_by)?.display_name : undefined;

  const handleSave = async () => {
    setIsSaving(true);
    try {
      const saved = await service.setKey(workspaceSlug, projectId, pageId, blockId, {
        ...(kind === "quiz" ? { answers: mergeKeyAnswers(keyState.key?.answers ?? {}, answers) } : {}),
        expected_users: expectedUsers,
      });
      void globalMutate(quizKeyKey(pageId, blockId), saved, { revalidate: false });
      void globalMutate(quizStatusKey(pageId, blockId));
      onSaved();
      setToast({ type: "success", title: t("page_quiz_block.key.saved") });
      onClose();
    } catch (error) {
      setToast({
        type: "error",
        title: t("page_quiz_block.key.save_failed"),
        message: error instanceof ApiError ? error.error : undefined,
      });
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <form
      className="flex min-h-0 flex-1 flex-col"
      onSubmit={(event) => {
        event.preventDefault();
        void handleSave();
      }}
    >
      <DrawerBody>
        <div className="space-y-5 text-13">
          <p className="text-12 text-tertiary">
            {keyState.key
              ? t("page_quiz_block.key.revision", {
                  revision: keyState.key.revision,
                  date: renderFormattedDate(keyState.key.created_at) ?? "",
                  name: savedBy ?? t("page_query_block.unknown_user"),
                })
              : t("page_quiz_block.key.no_revision")}
          </p>
          <div className="space-y-1.5">
            <span className="font-medium text-primary">{t("page_quiz_block.key.people")}</span>
            <MemberSelect
              projectId={projectId}
              value={expectedUsers}
              onChange={setExpectedUsers}
              placeholder={t("page_quiz_block.key.people_placeholder")}
              multiple
              variant="select-ghost-md"
            />
            <p className="text-12 text-tertiary">{t("page_quiz_block.key.people_hint")}</p>
          </div>
          {kind === "quiz" && (
            <div className="space-y-4">
              {keyState.draft_key_complete === false && (
                <p className="text-12 text-warning-primary">{t("page_quiz_block.key.draft_incomplete")}</p>
              )}
              {hasVersionInForce && keyState.key_complete === false && (
                <p className="text-12 text-warning-primary">{t("page_quiz_block.key.in_force_incomplete")}</p>
              )}
              {numberQuestions(questions).map(({ question, number, key }) => {
                const label = `${number}. ${question.text || t("page_quiz_block.untitled_question")}`;
                const id = question.id;
                return (
                  <div key={key} className="space-y-1">
                    <RadioGroupField
                      label={label}
                      name={`key-${key}`}
                      size="md"
                      density="compact"
                      disabled={!id}
                      value={(id && answers[id]) || null}
                      onValueChange={(value) => {
                        if (!id || typeof value !== "string") return;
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
                    {!id && <p className="text-12 text-tertiary">{t("page_quiz_block.key.not_saved")}</p>}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </DrawerBody>
      <DrawerFooter>
        {uncovered.length > 0 && (
          <span className="mr-auto text-12 text-warning-primary">
            {t("page_quiz_block.key.uncovered", { count: uncovered.length, numbers: uncovered.join(", ") })}
          </span>
        )}
        <Button variant="secondary" size="md" stretch="auto" onClick={onClose} label={t("cancel")} />
        <Button variant="primary" size="md" stretch="auto" type="submit" loading={isSaving} label={t("save")} />
      </DrawerFooter>
    </form>
  );
});

/**
 * The answer key and the expected people, in a side panel for quiz managers. Neither is page
 * content: they are saved as a settings revision of their own and never enter the document.
 */
export const PageQuizKeyPanel = observer(function PageQuizKeyPanel(props: Props) {
  const { isOpen, onClose, workspaceSlug, projectId, pageId, blockId, kind } = props;
  const { t } = useTranslation();
  const { data: keyState, error } = useSWR<TPageQuizKeyState, unknown>(
    isOpen ? quizKeyKey(pageId, blockId) : null,
    () => service.getKey(workspaceSlug, projectId, pageId, blockId),
    { revalidateOnFocus: false }
  );

  return (
    <Drawer
      open={isOpen}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      modal
      swipeDirection="right"
    >
      <DrawerPanel variant="overlay" side="end" size="sm" backdrop>
        <DrawerHeader>
          <DrawerHeaderContent>
            <DrawerTitle>
              {kind === "quiz" ? t("page_quiz_block.manage.key") : t("page_quiz_block.manage.people")}
            </DrawerTitle>
            <DrawerDescription>{t("page_quiz_block.key.description")}</DrawerDescription>
          </DrawerHeaderContent>
          <DrawerHeaderActions side="end">
            <DrawerClose
              render={
                <IconButton variant="ghost" size="md" aria-label={t("close")} icon={<Icon icon={CloseOutline} />} />
              }
            />
          </DrawerHeaderActions>
        </DrawerHeader>
        {error ? (
          <DrawerBody>
            <p className="text-13 text-tertiary">{t("page_quiz_block.key.load_failed")}</p>
          </DrawerBody>
        ) : keyState ? (
          <KeyForm {...props} keyState={keyState} />
        ) : (
          <DrawerBody>
            <p className="text-13 text-tertiary">{t("page_quiz_block.loading")}</p>
          </DrawerBody>
        )}
      </DrawerPanel>
    </Drawer>
  );
});
