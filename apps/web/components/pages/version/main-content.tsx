/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useId, useMemo, useState } from "react";
import { observer } from "mobx-react";
import { useRouter, useSearchParams } from "next/navigation";
import useSWR from "swr";
import { ShowOutline, WarningTriangleOutline } from "@makeplane/propel/icons";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { Select, SelectContent, SelectItem, SelectList, SelectTrigger } from "@makeplane/propel/components/select";
import { useTranslation } from "@plane/i18n";
import { setToast } from "@plane/blocks/toast";
import type { TPageVersion } from "@plane/types";
import { isJSONContentEmpty, renderFormattedDate, renderFormattedTime } from "@plane/utils";
// helpers
import type { EPageStoreType } from "@/hooks/store";
import { useQueryParams } from "@/hooks/use-query-params";
// local imports
import {
  COMPARE_IN_FORCE,
  COMPARE_PREVIOUS,
  CURRENT_PAGE_VERSION,
  PAGE_VERSION_COMPARE_QUERY_PARAM,
  compareVersionId,
  previousVersionId,
} from "./compare";
import type { TPageVersionCompareTarget } from "./compare";
import { buildPageVersionDiff } from "./diff";
import { toJSONContent } from "./json-content";
import type { TVersionEditorProps } from "./editor";

/** The page body as it is now, read from the editor. */
export type TCurrentPageDocument = { json: object | undefined; html: string };

/** The version in force (approved, else the baseline), when the project has page approvals. */
export type TInForceVersion = { id: string; label: string };

type Props = {
  activeVersion: string | null;
  editorComponent: React.FC<TVersionEditorProps>;
  fetchAllVersions: (pageId: string) => Promise<TPageVersion[] | undefined>;
  fetchVersionDetails: (pageId: string, versionId: string) => Promise<TPageVersion | undefined>;
  /** Reads the page as it is now, for comparing it with a saved version. */
  getCurrentDocument?: () => TCurrentPageDocument | undefined;
  handleClose: () => void;
  handleRestore: (descriptionHTML: string) => Promise<void>;
  inForceVersion?: TInForceVersion | null;
  pageId: string;
  restoreEnabled: boolean;
  storeType: EPageStoreType;
};

/** A stand-in version for the page as it is now, so it can be shown and compared like a saved one. */
const currentPageVersion = (pageId: string, document: TCurrentPageDocument | undefined): TPageVersion | undefined => {
  if (!document) return undefined;
  const now = new Date().toISOString();
  return {
    created_at: now,
    created_by: null,
    description_html: document.html,
    description_json: document.json,
    id: CURRENT_PAGE_VERSION,
    last_saved_at: now,
    owned_by: "",
    page: pageId,
    updated_at: now,
    updated_by: null,
    workspace: "",
  };
};

/** Loads the version to compare with and builds the highlighted diff. */
const useVersionDiff = (args: {
  pageId: string;
  activeVersion: string | null;
  versionDetails: TPageVersion | undefined;
  compareTarget: TPageVersionCompareTarget | null;
  inForceVersionId: string | null | undefined;
  fetchAllVersions: Props["fetchAllVersions"];
  fetchVersionDetails: Props["fetchVersionDetails"];
}) => {
  const {
    pageId,
    activeVersion,
    versionDetails,
    compareTarget,
    inForceVersionId,
    fetchAllVersions,
    fetchVersionDetails,
  } = args;

  // shares its key with the navigation pane timeline, so this is usually cached
  const { data: versionsList } = useSWR(
    pageId ? `PAGE_VERSIONS_LIST_${pageId}` : null,
    pageId ? () => fetchAllVersions(pageId) : null
  );

  const previousVersion = previousVersionId(versionsList, activeVersion);
  const baseVersion = compareVersionId({
    target: compareTarget,
    versions: versionsList,
    activeVersion,
    inForceVersionId,
  });

  const { data: baseVersionDetails } = useSWR(
    pageId && baseVersion ? `PAGE_VERSION_${baseVersion}` : null,
    pageId && baseVersion ? () => fetchVersionDetails(pageId, baseVersion) : null
  );

  // Both sides have to be in hand, or a still-loading fetch reads as a full rewrite.
  const diffContent = useMemo(() => {
    if (!baseVersion || !versionDetails || baseVersionDetails?.id !== baseVersion) return null;
    const current = toJSONContent(versionDetails.description_json);
    if (isJSONContentEmpty(current)) return null;
    return buildPageVersionDiff(toJSONContent(baseVersionDetails.description_json), current);
  }, [baseVersion, baseVersionDetails, versionDetails]);

  const hasContent = !isJSONContentEmpty(toJSONContent(versionDetails?.description_json));
  const canCompareWithInForce = !!inForceVersionId && inForceVersionId !== activeVersion;
  const otherVersions = (versionsList ?? []).filter((version) => version.id !== activeVersion);
  const compareEnabled = hasContent && (!!previousVersion || canCompareWithInForce || otherVersions.length > 0);

  return { diffContent, compareEnabled, previousVersion, canCompareWithInForce, otherVersions };
};

function VersionLoadError(props: { onRetry: () => Promise<unknown> }) {
  const { onRetry } = props;
  const [isRetrying, setIsRetrying] = useState(false);

  const handleRetry = async () => {
    setIsRetrying(true);
    await onRetry();
    setIsRetrying(false);
  };

  return (
    <div className="grid flex-grow place-items-center">
      <div className="flex flex-col items-center gap-4 text-center">
        <span className="grid size-11 flex-shrink-0 place-items-center text-tertiary">
          <WarningTriangleOutline className="size-10" />
        </span>
        <div>
          <h6 className="text-16 font-semibold">Something went wrong!</h6>
          <p className="text-13 text-tertiary">The version could not be loaded, please try again.</p>
        </div>
        <Button
          variant="ghost"
          size="sm"
          stretch="auto"
          label="Try again"
          onClick={() => void handleRetry()}
          loading={isRetrying}
        />
      </div>
    </div>
  );
}

type TCompareOption = { value: TPageVersionCompareTarget; label: string };

const versionTimestamp = (version: Pick<TPageVersion, "last_saved_at">) =>
  `${renderFormattedDate(version.last_saved_at)} ${renderFormattedTime(version.last_saved_at)}`;

function VersionHeaderActions(props: {
  compareEnabled: boolean;
  compareTarget: TPageVersionCompareTarget | null;
  compareOptions: TCompareOption[];
  onToggleCompare: () => void;
  onCompareTargetChange: (target: TPageVersionCompareTarget) => void;
  restoreEnabled: boolean;
  isRestoring: boolean;
  onRestore: () => void;
}) {
  const {
    compareEnabled,
    compareTarget,
    compareOptions,
    onToggleCompare,
    onCompareTargetChange,
    restoreEnabled,
    isRestoring,
    onRestore,
  } = props;
  const { t } = useTranslation();
  const compareLabelId = useId();
  const isComparing = !!compareTarget;
  return (
    <div className="flex flex-shrink-0 items-center gap-2">
      {compareEnabled && isComparing && compareOptions.length > 0 && (
        <div className="flex items-center gap-2 text-13">
          <span id={compareLabelId} className="text-tertiary">
            {t("page_navigation_pane.tabs.info.version_history.compare_with")}
          </span>
          <Select<TPageVersionCompareTarget>
            items={compareOptions}
            value={compareTarget}
            onValueChange={(target) => {
              if (target) onCompareTargetChange(target);
            }}
          >
            <SelectTrigger size="md" aria-labelledby={compareLabelId} />
            <SelectContent side="bottom" align="end">
              <SelectList>
                {compareOptions.map((option) => (
                  <SelectItem key={option.value} value={option.value} size="md" label={option.label} />
                ))}
              </SelectList>
            </SelectContent>
          </Select>
        </div>
      )}
      {compareEnabled && (
        <Button
          variant={isComparing ? "primary" : "secondary"}
          size="sm"
          stretch="auto"
          aria-pressed={isComparing}
          label={t("page_navigation_pane.tabs.info.version_history.highlight_changes")}
          onClick={onToggleCompare}
        />
      )}
      {restoreEnabled && (
        <Button
          variant="primary"
          size="sm"
          stretch="auto"
          label={isRestoring ? "Restoring" : "Restore"}
          onClick={onRestore}
          loading={isRestoring}
        />
      )}
    </div>
  );
}

export const PageVersionsMainContent = observer(function PageVersionsMainContent(props: Props) {
  const {
    activeVersion,
    editorComponent,
    fetchAllVersions,
    fetchVersionDetails,
    getCurrentDocument,
    handleClose,
    handleRestore,
    inForceVersion,
    pageId,
    restoreEnabled,
    storeType,
  } = props;
  // states
  const [isRestoring, setIsRestoring] = useState(false);
  // navigation
  const router = useRouter();
  const searchParams = useSearchParams();
  const { updateQueryParams } = useQueryParams();
  const { t } = useTranslation();
  // derived values
  const isCurrentPage = activeVersion === CURRENT_PAGE_VERSION;
  const compareTarget = searchParams.get(PAGE_VERSION_COMPARE_QUERY_PARAM);

  const {
    data: savedVersionDetails,
    error: versionDetailsError,
    mutate: mutateVersionDetails,
  } = useSWR<TPageVersion | undefined, unknown>(
    pageId && activeVersion && !isCurrentPage ? `PAGE_VERSION_${activeVersion}` : null,
    pageId && activeVersion ? () => fetchVersionDetails(pageId, activeVersion) : null
  );
  // the current page is read once when it is opened, not as it is typed
  const currentVersionDetails = useMemo(
    () => (isCurrentPage ? currentPageVersion(pageId, getCurrentDocument?.()) : undefined),
    [getCurrentDocument, isCurrentPage, pageId]
  );
  const versionDetails = isCurrentPage ? currentVersionDetails : savedVersionDetails;

  const { diffContent, compareEnabled, previousVersion, canCompareWithInForce, otherVersions } = useVersionDiff({
    pageId,
    activeVersion,
    versionDetails,
    compareTarget,
    inForceVersionId: inForceVersion?.id,
    fetchAllVersions,
    fetchVersionDetails,
  });

  const compareOptions: TCompareOption[] = [
    ...(previousVersion
      ? [{ value: COMPARE_PREVIOUS, label: t("page_navigation_pane.tabs.info.version_history.compare_previous") }]
      : []),
    ...(canCompareWithInForce && inForceVersion
      ? [
          {
            value: COMPARE_IN_FORCE,
            label: `${t("page_navigation_pane.tabs.info.version_history.compare_in_force")} · ${inForceVersion.label}`,
          },
        ]
      : []),
    ...otherVersions.map((version) => ({
      value: version.id,
      label:
        version.id === inForceVersion?.id
          ? `${versionTimestamp(version)} · ${inForceVersion.label}`
          : versionTimestamp(version),
    })),
  ];

  const setCompareTarget = (target: TPageVersionCompareTarget | null) => {
    const updatedRoute = target
      ? updateQueryParams({ paramsToAdd: { [PAGE_VERSION_COMPARE_QUERY_PARAM]: target } })
      : updateQueryParams({ paramsToRemove: [PAGE_VERSION_COMPARE_QUERY_PARAM] });
    router.replace(updatedRoute);
  };

  const handleToggleCompare = () => {
    if (compareTarget) return setCompareTarget(null);
    setCompareTarget(previousVersion ? COMPARE_PREVIOUS : (compareOptions[0]?.value ?? null));
  };

  const handleRestoreVersion = async () => {
    if (!restoreEnabled || isCurrentPage) return;
    setIsRestoring(true);
    try {
      await handleRestore(versionDetails?.description_html ?? "<p></p>");
      setToast({
        type: "success",
        title: "Page version restored.",
      });
      handleClose();
    } catch {
      setToast({
        type: "error",
        title: "Failed to restore page version.",
      });
    } finally {
      setIsRestoring(false);
    }
  };

  const VersionEditor = editorComponent;

  if (versionDetailsError && !isCurrentPage) {
    return (
      <div className="flex flex-grow flex-col overflow-hidden">
        <VersionLoadError onRetry={() => mutateVersionDetails()} />
      </div>
    );
  }

  let title = "Loading version details";
  if (isCurrentPage) title = t("page_navigation_pane.tabs.info.version_history.current_version");
  else if (versionDetails) title = versionTimestamp(versionDetails);

  return (
    <div className="flex flex-grow flex-col overflow-hidden">
      <div className="flex min-h-14 items-center justify-between gap-2 border-b border-subtle px-5 py-3">
        <div className="flex items-center gap-4">
          <h6 className="text-14 font-medium">{title}</h6>
          <span className="flex flex-shrink-0 items-center gap-1 rounded-sm bg-accent-primary/20 px-1.5 py-1 text-11 font-medium text-accent-primary">
            <ShowOutline className="size-3 flex-shrink-0" />
            View only
          </span>
        </div>
        <VersionHeaderActions
          compareEnabled={compareEnabled}
          compareTarget={compareTarget}
          compareOptions={compareOptions}
          onToggleCompare={handleToggleCompare}
          onCompareTargetChange={setCompareTarget}
          restoreEnabled={restoreEnabled && !isCurrentPage}
          isRestoring={isRestoring}
          onRestore={() => void handleRestoreVersion()}
        />
      </div>
      <div className="vertical-scrollbar scrollbar-sm h-full overflow-y-scroll pt-8">
        <VersionEditor
          activeVersion={activeVersion}
          diffContent={diffContent}
          storeType={storeType}
          versionDetails={versionDetails}
        />
      </div>
    </div>
  );
});
