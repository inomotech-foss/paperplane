/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { observer } from "mobx-react";
import { useRouter } from "next/navigation";
// plane imports
import type { CollaborationState } from "@plane/editor";
import { COMMENT_MARK_DATA_ATTRIBUTE, EDITOR_COMMENT_CREATE_EVENT } from "@plane/editor";
import { useTranslation } from "@plane/i18n";
import type {
  TDocumentPayload,
  TPage,
  TPageVersion,
  TStoredPageDescription,
  TWebhookConnectionQueryParams,
} from "@plane/types";
// hooks
import { usePageEditorRef } from "@/hooks/use-page-editor-ref";
import { usePageFallback } from "@/hooks/use-page-fallback";
import { useUnsyncedChangesPrompt } from "@/hooks/use-unsynced-changes-prompt";
import type { PageUpdateHandler, TCustomEventHandlers } from "@/hooks/use-realtime-page-events";
import { usePagesPaneExtensions, useExtendedEditorProps } from "@/hooks/pages";
import type { EPageStoreType } from "@/hooks/store";
// store
import type { TPageInstance } from "@/store/pages/base-page";
// hooks
import { useQueryParams } from "@/hooks/use-query-params";
// ui
import { Banner } from "@makeplane/propel/components/banner";
import { useProject } from "@/hooks/store/use-project";
// local imports
import { PageApprovalBanner } from "../approval/banner";
import { PageApprovedVersionView } from "../approval/approved-view";
import { EditorContentLoader } from "../loaders/editor-content-loader";
import { PageNavigationPaneRoot, PAGE_NAVIGATION_PANE_TABS_QUERY_PARAM } from "../navigation-pane";
import { setPendingCommentThread } from "../navigation-pane/tab-panels/comments/pending-thread";
import { PageVersionsOverlay } from "../version";
import type { TCurrentPageDocument, TInForceVersion } from "../version/main-content";
import { PagesVersionEditor } from "../version/editor";
import { getCommentEventThreadId } from "./comment-event";
import { PageEditorBody } from "./editor-body";
import { PageSyncTimeoutBanner } from "./sync-timeout-banner";
import type { TEditorBodyConfig, TEditorBodyHandlers } from "./editor-body";
import { PageEditorToolbarRoot } from "./toolbar/root";

export type TPageRootHandlers = {
  create: (payload: Partial<TPage>) => Promise<Partial<TPage> | undefined>;
  fetchAllVersions: (pageId: string) => Promise<TPageVersion[] | undefined>;
  fetchDescriptionBinary: () => Promise<TStoredPageDescription>;
  fetchVersionDetails: (pageId: string, versionId: string) => Promise<TPageVersion | undefined>;
  updateDescription: (document: TDocumentPayload) => Promise<void>;
} & TEditorBodyHandlers;

export type TPageRootConfig = TEditorBodyConfig;

type TPageRootProps = {
  config: TPageRootConfig;
  handlers: TPageRootHandlers;
  page: TPageInstance;
  storeType: EPageStoreType;
  webhookConnectionParams: TWebhookConnectionQueryParams;
  projectId?: string;
  workspaceSlug: string;
  customRealtimeEventHandlers?: TCustomEventHandlers;
};

export const PageRoot = observer(function PageRoot(props: TPageRootProps) {
  const {
    config,
    handlers,
    page,
    projectId,
    storeType,
    webhookConnectionParams,
    workspaceSlug,
    customRealtimeEventHandlers,
  } = props;
  // states
  const [editorReady, setEditorReady] = useState(false);
  const [collaborationState, setCollaborationState] = useState<CollaborationState | null>(null);
  const [showContentTooLargeBanner, setShowContentTooLargeBanner] = useState(false);
  // translation
  const { t } = useTranslation();
  // navigation
  const router = useRouter();
  const { updateQueryParams } = useQueryParams();
  // derived values
  const {
    approval,
    canCurrentUserEditPage,
    isContentEditable,
    editor: { setEditorRef },
  } = page;
  // approvals: readers see the version in force (approved or baseline), editors the draft unless they switch
  const { getProjectById } = useProject();
  const approvalsEnabled = !!(projectId && getProjectById(projectId)?.is_page_approval_enabled);
  const approvedVersionId = approval.status?.in_force_version;
  const showsApprovedVersion = !!approvedVersionId && approval.showsApproved(canCurrentUserEditPage);
  // hold the body back until a reader's status is in, so the draft never flashes up first
  const isApprovalPending = approvalsEnabled && !canCurrentUserEditPage && !approval.status && !approval.loadFailed;
  const { editorRef, editorRefCallback } = usePageEditorRef(setEditorRef);
  // page fallback
  const { isFetchingFallbackBinary } = usePageFallback({
    editorRef,
    fetchPageDescription: handlers.fetchDescriptionBinary,
    page,
    collaborationState,
    updatePageDescription: handlers.updateDescription,
  });
  useUnsyncedChangesPrompt(collaborationState);

  const handleEditorReady = useCallback(
    (status: boolean) => {
      setEditorReady(status);
      if (editorRef.current) setEditorRef(editorRef.current);
    },
    [editorRef, setEditorRef]
  );

  useEffect(() => {
    const timer = setTimeout(() => setEditorRef(editorRef.current), 0);
    return () => clearTimeout(timer);
  }, [editorRef, isContentEditable, setEditorRef]);

  // Get extensions and navigation logic from hook
  const {
    editorExtensionHandlers,
    navigationPaneExtensions,
    handleOpenNavigationPane,
    handleCloseNavigationPane,
    isNavigationPaneOpen,
  } = usePagesPaneExtensions({
    page,
    editorRef,
  });

  const mergedCustomEventHandlers: TCustomEventHandlers = useMemo(() => {
    const errorHandler: PageUpdateHandler<"error"> = (params) => {
      if (params.data.error_code === "content_too_large") setShowContentTooLargeBanner(true);
      customRealtimeEventHandlers?.error?.(params);
    };
    return { ...customRealtimeEventHandlers, error: errorHandler };
  }, [customRealtimeEventHandlers]);

  // Get extended editor extensions configuration
  const extendedEditorProps = useExtendedEditorProps({
    workspaceSlug,
    page,
    storeType,
    fetchEntity: handlers.fetchEntity,
    getRedirectionLink: handlers.getRedirectionLink,
    extensionHandlers: editorExtensionHandlers,
    projectId,
  });

  // version history compares saved versions with the version in force and with the page as it is now
  const inForceLabel = approval.status?.in_force_label;
  const inForceVersion: TInForceVersion | null = useMemo(
    () => (approvedVersionId && inForceLabel ? { id: approvedVersionId, label: inForceLabel } : null),
    [approvedVersionId, inForceLabel]
  );
  const getCurrentDocument = useCallback((): TCurrentPageDocument | undefined => {
    const document = editorRef.current?.getDocument();
    if (document) return { json: document.json ?? undefined, html: document.html };
    // the editor is not mounted while the version in force is on screen: take the last saved body
    if (!page.description_html && !page.description_json) return undefined;
    return { json: page.description_json, html: page.description_html ?? "<p></p>" };
  }, [editorRef, page]);

  const handleRestoreVersion = useCallback(
    async (descriptionHTML: string) => {
      editorRef.current?.clearEditor();
      editorRef.current?.setEditorValue(descriptionHTML);
    },
    [editorRef]
  );

  // reset editor ref on unmount
  useEffect(
    () => () => {
      setEditorRef(null);
    },
    [setEditorRef]
  );

  // Open the comments tab when a comment is created from the editor selection
  // menu, or when a highlighted comment range is clicked.
  useEffect(() => {
    const openCommentsTab = (threadId?: string) => {
      if (threadId) setPendingCommentThread(threadId);
      handleOpenNavigationPane();
      const updatedRoute = updateQueryParams({
        paramsToAdd: { [PAGE_NAVIGATION_PANE_TABS_QUERY_PARAM]: "comments" },
      });
      router.push(updatedRoute);
    };
    const onCreate = (event: Event) => openCommentsTab(getCommentEventThreadId(event));
    const onMarkClick = (event: MouseEvent) => {
      const target = event.target instanceof Element ? event.target.closest(`[${COMMENT_MARK_DATA_ATTRIBUTE}]`) : null;
      if (target) openCommentsTab();
    };
    document.addEventListener(EDITOR_COMMENT_CREATE_EVENT, onCreate);
    document.addEventListener("click", onMarkClick);
    return () => {
      document.removeEventListener(EDITOR_COMMENT_CREATE_EVENT, onCreate);
      document.removeEventListener("click", onMarkClick);
    };
  }, [handleOpenNavigationPane, router, updateQueryParams]);

  return (
    <div className="relative flex size-full overflow-hidden transition-all duration-300 ease-in-out">
      <div className="flex size-full flex-col overflow-hidden">
        <PageEditorToolbarRoot
          handleOpenNavigationPane={handleOpenNavigationPane}
          isNavigationPaneOpen={isNavigationPaneOpen}
          page={page}
        />
        {showContentTooLargeBanner && (
          <Banner placement="page" variant="warning" title={t("page_content_limit_banner.message")} />
        )}
        <PageSyncTimeoutBanner collaborationState={collaborationState} />
        <PageApprovalBanner page={page} />
        {isApprovalPending && (
          <div className="size-full px-5 pt-8">
            <EditorContentLoader />
          </div>
        )}
        {showsApprovedVersion && (
          <PageApprovedVersionView
            page={page}
            approvedVersionId={approvedVersionId}
            fetchVersionDetails={handlers.fetchVersionDetails}
            pageId={page.id ?? ""}
            storeType={storeType}
          />
        )}
        {!showsApprovedVersion && !isApprovalPending && (
          <PageEditorBody
            config={config}
            customRealtimeEventHandlers={mergedCustomEventHandlers}
            editorReady={editorReady}
            editorForwardRef={editorRefCallback}
            handleEditorReady={handleEditorReady}
            handleOpenNavigationPane={handleOpenNavigationPane}
            handlers={handlers}
            isNavigationPaneOpen={isNavigationPaneOpen}
            page={page}
            projectId={projectId}
            storeType={storeType}
            webhookConnectionParams={webhookConnectionParams}
            workspaceSlug={workspaceSlug}
            extendedEditorProps={extendedEditorProps}
            isFetchingFallbackBinary={isFetchingFallbackBinary}
            onCollaborationStateChange={setCollaborationState}
          />
        )}
        {/* Last, so it covers editor controls that share its z-index */}
        <PageVersionsOverlay
          editorComponent={PagesVersionEditor}
          fetchAllVersions={handlers.fetchAllVersions}
          fetchVersionDetails={handlers.fetchVersionDetails}
          getCurrentDocument={getCurrentDocument}
          handleRestore={handleRestoreVersion}
          inForceVersion={inForceVersion}
          pageId={page.id ?? ""}
          restoreEnabled={isContentEditable}
          storeType={storeType}
        />
      </div>
      <PageNavigationPaneRoot
        storeType={storeType}
        handleClose={handleCloseNavigationPane}
        isNavigationPaneOpen={isNavigationPaneOpen}
        page={page}
        versionHistory={{
          fetchAllVersions: handlers.fetchAllVersions,
          fetchVersionDetails: handlers.fetchVersionDetails,
        }}
        extensions={navigationPaneExtensions}
      />
    </div>
  );
});
