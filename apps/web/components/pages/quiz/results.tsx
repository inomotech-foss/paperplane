/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
import useSWR from "swr";
// plane imports
import { Badge } from "@makeplane/propel/components/badge";
import { Button } from "@makeplane/propel/components/button";
import type { TQuizBlockKind } from "@plane/editor";
import { useTranslation } from "@plane/i18n";
import { renderFormattedDate } from "@plane/utils";
// components
import { DataTable } from "@/components/common/data-table";
import type { DataTableColumn } from "@/components/common/data-table";
// services
import { PageQuizService } from "@/services/page";
import type { TPageQuizStatusRow } from "@/services/page";
// store
import { STATUS_KEYS, quizStatusKey, statusCounts, statusVariant } from "@/store/pages/page-quiz";

const service = new PageQuizService();

type TStatusFields = Pick<
  TPageQuizStatusRow,
  | "user_id"
  | "user_display"
  | "is_active"
  | "status"
  | "confirmed_revision"
  | "confirmed_at"
  | "first_passed_at"
  | "best_score"
  | "total"
  | "attempts"
  | "last_attempt_at"
>;

const date = (value: string | null) => (value ? (renderFormattedDate(value) ?? value) : "–");

/** The person, marked when they are no longer an active member. */
export function QuizPersonCell(props: { row: Pick<TStatusFields, "user_display" | "is_active"> }) {
  const { row } = props;
  const { t } = useTranslation();
  return (
    <span className={row.is_active ? undefined : "text-tertiary"}>
      {row.user_display || t("page_query_block.unknown_user")}
      {!row.is_active && ` (${t("page_quiz_block.results.inactive")})`}
    </span>
  );
}

export function QuizStatusBadge(props: { row: Pick<TStatusFields, "status" | "confirmed_revision"> }) {
  const { row } = props;
  const { t } = useTranslation();
  const label = t(STATUS_KEYS[row.status]);
  const revision =
    row.status === "outdated" && row.confirmed_revision !== null
      ? ` · ${t("page_quiz_block.results.revision", { revision: row.confirmed_revision })}`
      : "";
  return <Badge variant={statusVariant(row.status)} size="sm" label={`${label}${revision}`} />;
}

/** The columns shared by the block's results and the acknowledgement report. */
export const quizStatusColumns = <T extends TStatusFields>(
  t: (key: string, params?: Record<string, unknown>) => string,
  kind: TQuizBlockKind | "mixed"
): DataTableColumn<T>[] => {
  const columns: DataTableColumn<T>[] = [
    {
      key: "person",
      content: t("page_quiz_block.results.person"),
      tdRender: (row) => <QuizPersonCell row={row} />,
    },
    {
      key: "status",
      content: t("page_quiz_block.results.status"),
      tdRender: (row) => <QuizStatusBadge row={row} />,
    },
    {
      key: "confirmed_at",
      content: t("page_quiz_block.results.confirmed_at"),
      tdRender: (row) => date(row.confirmed_at),
    },
  ];
  if (kind !== "acknowledgement")
    columns.push(
      {
        key: "first_passed_at",
        content: t("page_quiz_block.results.first_passed_at"),
        tdRender: (row) => date(row.first_passed_at),
      },
      {
        key: "best_score",
        content: t("page_quiz_block.results.best_score"),
        tdRender: (row) => (row.best_score !== null && row.total ? `${row.best_score}/${row.total}` : "–"),
      }
    );
  columns.push(
    {
      key: "attempts",
      content: t("page_quiz_block.results.attempts"),
      tdRender: (row) => String(row.attempts),
    },
    {
      key: "last_attempt_at",
      content: t("page_quiz_block.results.last_attempt_at"),
      tdRender: (row) => date(row.last_attempt_at),
    }
  );
  return columns;
};

type Props = {
  workspaceSlug: string;
  projectId: string;
  pageId: string;
  blockId: string;
  kind: TQuizBlockKind;
};

/** Everyone expected to confirm or pass, for quiz managers: a summary that opens into a table. */
export const PageQuizResults = observer(function PageQuizResults(props: Props) {
  const { workspaceSlug, projectId, pageId, blockId, kind } = props;
  const { t } = useTranslation();
  const [isOpen, setIsOpen] = useState(false);
  const { data, error, isLoading } = useSWR<TPageQuizStatusRow[], unknown>(
    quizStatusKey(pageId, blockId),
    () => service.getStatus(workspaceSlug, projectId, pageId, blockId),
    { revalidateOnFocus: false }
  );

  if (error) return <p className="text-12 text-tertiary">{t("page_quiz_block.results.error")}</p>;
  const rows = data ?? [];
  const counts = statusCounts(rows);

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-12 text-secondary">
          {isLoading ? t("page_quiz_block.loading") : t("page_quiz_block.results.summary", counts)}
        </span>
        <Button
          variant="ghost"
          size="sm"
          stretch="auto"
          label={isOpen ? t("page_quiz_block.results.hide") : t("page_quiz_block.results.show")}
          onClick={() => setIsOpen((open) => !open)}
        />
      </div>
      {isOpen &&
        (rows.length === 0 && !isLoading ? (
          <p className="text-12 text-tertiary">{t("page_quiz_block.results.empty")}</p>
        ) : (
          <DataTable
            columns={quizStatusColumns<TPageQuizStatusRow>(t, kind)}
            data={rows}
            keyExtractor={(row) => row.user_id}
            isLoading={isLoading}
          />
        ))}
    </div>
  );
});
