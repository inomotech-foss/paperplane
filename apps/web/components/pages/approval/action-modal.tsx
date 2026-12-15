/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
import { useRouter } from "next/navigation";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { Checkbox } from "@makeplane/propel/components/checkbox";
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
import { Field } from "@makeplane/propel/components/field";
import { TextArea, TextAreaGroup } from "@makeplane/propel/components/text-area";
import { DateSelect } from "@plane/blocks/property-select";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { ApiError } from "@plane/services";
import { getDate, renderFormattedPayloadDate } from "@plane/utils";
// store
import { useQueryParams } from "@/hooks/use-query-params";
import type { PageApprovalStore } from "@/store/pages/page-approval.store";
import { isBaselineInForce } from "@/store/pages/page-approval";
// local imports
import { changesSinceInForceParams } from "./changes-link";

export type TPageApprovalAction = "submit" | "approve" | "reject";

const COPY: Record<TPageApprovalAction, { title: string; button: string; done: string; placeholder: string }> = {
  submit: {
    title: "Submit for review",
    button: "Submit",
    done: "Submitted for review.",
    placeholder: "What changed, and why (optional)",
  },
  approve: {
    title: "Approve this version",
    button: "Approve",
    done: "Version approved. It is now the version in force.",
    placeholder: "Approval note (optional)",
  },
  reject: {
    title: "Reject this version",
    button: "Reject",
    done: "Version rejected.",
    placeholder: "Why is this version rejected? (required)",
  },
};

type Props = {
  action: TPageApprovalAction | undefined;
  approval: PageApprovalStore;
  onClose: () => void;
};

/** Reads the refusal the API sends back, so the toast says why. */
const errorMessage = (error: unknown) => (error instanceof ApiError && error.error) || "Please try again.";

type FormProps = {
  action: TPageApprovalAction;
  approval: PageApprovalStore;
  onClose: () => void;
  onSubmittingChange: (isSubmitting: boolean) => void;
};

/**
 * The form mounts fresh for each opened action (keyed by the parent), so its
 * state starts from the props instead of being reset by an effect.
 */
const PageApprovalActionForm = observer(function PageApprovalActionForm(props: FormProps) {
  const { action, approval, onClose, onSubmittingChange } = props;
  // states
  const [comment, setComment] = useState("");
  const [editorial, setEditorial] = useState(false);
  const [reviewDate, setReviewDate] = useState<Date | null>(() => getDate(approval.status?.next_review_date) ?? null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  // The earliest review date is fixed when the form opens, not on every render.
  const [minReviewDate] = useState(() => new Date());
  // derived values
  const router = useRouter();
  const { updateQueryParams } = useQueryParams();
  const { t } = useTranslation();
  const copy = COPY[action];
  // an approver compares the version under review with the version in force before deciding
  const reviewedVersion = action === "submit" ? undefined : approval.status?.submitted_version;
  const canShowChanges = !!reviewedVersion && !!approval.status?.in_force_version;
  const isCommentMissing = action === "reject" && !comment.trim();
  // only a change to what is in force can be editorial
  const canMarkEditorial = action === "approve" && !!approval.status?.in_force_version;

  const handleSubmit = async () => {
    if (isCommentMissing) return;
    setIsSubmitting(true);
    onSubmittingChange(true);
    try {
      if (action === "submit") await approval.submit(comment);
      if (action === "approve")
        await approval.approve(
          comment,
          reviewDate ? (renderFormattedPayloadDate(reviewDate) ?? null) : null,
          canMarkEditorial && editorial
        );
      if (action === "reject") await approval.reject(comment);
      setToast({ type: "success", title: copy.done });
      onClose();
    } catch (error) {
      setToast({ type: "error", title: "Could not update the review.", message: errorMessage(error) });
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
            <DialogTitle>{copy.title}</DialogTitle>
          </DialogHeading>
        </DialogHeader>
        <DialogBody tabIndex={0}>
          <div className="space-y-3">
            {canShowChanges && (
              <Button
                variant="ghost"
                size="sm"
                stretch="auto"
                label={
                  isBaselineInForce(approval.status)
                    ? "Show changes against the baseline"
                    : "Show changes against the approved version"
                }
                onClick={() => {
                  onClose();
                  router.push(updateQueryParams({ paramsToAdd: changesSinceInForceParams(reviewedVersion) }));
                }}
              />
            )}
            <Field name="comment">
              <TextAreaGroup resize="none">
                <TextArea
                  size="md"
                  surface="field"
                  autoResize
                  maxRows={8}
                  name="comment"
                  aria-label="Comment"
                  placeholder={copy.placeholder}
                  value={comment}
                  onChange={(event) => setComment(event.target.value)}
                />
              </TextAreaGroup>
            </Field>
            {action === "approve" && (
              <div className="flex items-center justify-between gap-2 text-13 text-secondary">
                <span>Next review</span>
                <DateSelect
                  value={reviewDate}
                  onChange={setReviewDate}
                  minDate={minReviewDate}
                  placeholder="In a year"
                  clearable
                  clearLabel="In a year"
                  variant="pill-md"
                />
              </div>
            )}
            {canMarkEditorial && (
              <div className="flex items-start gap-2 text-13 text-secondary">
                <Checkbox
                  checked={editorial}
                  onCheckedChange={setEditorial}
                  aria-labelledby="page-approval-editorial-label"
                  aria-describedby="page-approval-editorial-description"
                />
                <span className="flex flex-col gap-0.5">
                  <span id="page-approval-editorial-label">{t("page_approval_editorial.label")}</span>
                  <span id="page-approval-editorial-description" className="text-12 text-tertiary">
                    {t("page_approval_editorial.description")}
                  </span>
                </span>
              </div>
            )}
          </div>
        </DialogBody>
      </DialogMain>
      <DialogActions>
        <Button variant="secondary" size="md" stretch="auto" onClick={onClose} label="Cancel" />
        <Button
          variant={action === "reject" ? "danger" : "primary"}
          size="md"
          stretch="auto"
          type="submit"
          disabled={isCommentMissing}
          loading={isSubmitting}
          label={copy.button}
        />
      </DialogActions>
    </form>
  );
});

export const PageApprovalActionModal = observer(function PageApprovalActionModal(props: Props) {
  const { action, approval, onClose } = props;
  const [isSubmitting, setIsSubmitting] = useState(false);

  return (
    <Dialog
      open={!!action}
      onOpenChange={(open) => {
        if (!open && !isSubmitting) onClose();
      }}
    >
      <DialogContent size="md">
        {action && (
          <PageApprovalActionForm
            key={action}
            action={action}
            approval={approval}
            onClose={onClose}
            onSubmittingChange={setIsSubmitting}
          />
        )}
      </DialogContent>
    </Dialog>
  );
});
