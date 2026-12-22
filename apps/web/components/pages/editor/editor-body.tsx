/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { observer } from "mobx-react";
// plane imports
import { LIVE_BASE_PATH, LIVE_BASE_URL } from "@plane/constants";
import { CollaborativeDocumentEditorWithRef } from "@plane/editor";
import type {
  CollaborationState,
  EditorRefApi,
  EditorTitleRefApi,
  TAwarenessUser,
  TDiagramEditorProps,
  TDisplayConfig,
  TEmbedRenderProps,
  TFileHandler,
  TQueryBlockHandlerProps,
  TQuizBlockHandlerProps,
  TRealtimeConfig,
  TServerHandler,
  TWorkItemEmbedHandlerProps,
} from "@plane/editor";
import { useTranslation } from "@plane/i18n";
import type { TSearchEntityRequestPayload, TSearchResponse, TWebhookConnectionQueryParams } from "@plane/types";
import { ERowVariant, Row } from "@plane/blocks/layout";
import { cn, generateRandomColor, getSharePointEmbedUrl, hslToHex } from "@plane/utils";
// components
import { useWritingAssistant } from "@/components/editor/ai/use-writing-assistant";
import { EditorMentionsRoot } from "@/components/editor/embeds/mentions";
// hooks
import { useEditorMention } from "@/hooks/editor";
import { useInstance } from "@/hooks/store/use-instance";
import { useMember } from "@/hooks/store/use-member";
import { useWorkspace } from "@/hooks/store/use-workspace";
import { useUser } from "@/hooks/store/user";
import { usePageFilters } from "@/hooks/use-page-filters";
import { useParseEditorContent } from "@/hooks/use-parse-editor-content";
// plane web imports
import type { TCustomEventHandlers } from "@/hooks/use-realtime-page-events";
import { useRealtimePageEvents } from "@/hooks/use-realtime-page-events";
import { useFocusEmptyTitle } from "@/hooks/use-focus-empty-title";
import { useRealtimeServerEvents } from "@/hooks/use-realtime-server-events";
import type { TExtendedEditorExtensionsConfig } from "@/hooks/pages";
import type { EPageStoreType } from "@/hooks/store";
import { useEditorFlagging } from "@/hooks/use-editor-flagging";
import { isSyncTimeout } from "@/lib/collaboration-stage";
// store
import type { TPageInstance } from "@/store/pages/base-page";
// local imports
import { PageContentLoader } from "../loaders/page-content-loader";
import { PageQuizBlock } from "../quiz";
import { PageAttachmentsBlock } from "./attachments-block";
import { PageChildPagesBlock } from "./child-pages-block";
import { PageQueryBlock } from "./query-block";
import { PageDiagramEditor } from "./diagram-editor";
import { isOriginAllowed, PageEmbedBlock } from "./embed-block";
import { PageEditorHeaderRoot } from "./header";
import { PageContentBrowser } from "./summary";
import { PageWorkItemEmbedBlock } from "./work-item-embed-block";

export type TEditorBodyConfig = {
  fileHandler: TFileHandler;
};

export type TEditorBodyHandlers = {
  fetchEntity: (payload: TSearchEntityRequestPayload) => Promise<TSearchResponse>;
  getRedirectionLink: (pageId?: string) => string;
};

type Props = {
  config: TEditorBodyConfig;
  editorReady: boolean;
  editorForwardRef: React.Ref<EditorRefApi>;
  handleEditorReady: (status: boolean) => void;
  handleOpenNavigationPane: () => void;
  handlers: TEditorBodyHandlers;
  isNavigationPaneOpen: boolean;
  page: TPageInstance;
  webhookConnectionParams: TWebhookConnectionQueryParams;
  projectId?: string;
  workspaceSlug: string;
  storeType: EPageStoreType;
  customRealtimeEventHandlers?: TCustomEventHandlers;
  extendedEditorProps: TExtendedEditorExtensionsConfig;
  isFetchingFallbackBinary?: boolean;
  onCollaborationStateChange?: (state: CollaborationState) => void;
};

/**
 * Builds the collaboration WebSocket config from `window.location`. Web is a client-only app
 * (`ssr: false` in react-router.config.ts), so this never runs without a window, and the first
 * render already gets the config instead of switching to it after mount.
 */
function buildRealtimeConfig(webhookConnectionParams: TWebhookConnectionQueryParams): TRealtimeConfig | undefined {
  // Construct the WebSocket Collaboration URL
  try {
    const LIVE_SERVER_BASE_URL = LIVE_BASE_URL?.trim() || window.location.origin;
    const WS_LIVE_URL = new URL(LIVE_SERVER_BASE_URL);
    const isSecureEnvironment = window.location.protocol === "https:";
    WS_LIVE_URL.protocol = isSecureEnvironment ? "wss" : "ws";
    WS_LIVE_URL.pathname = `${LIVE_BASE_PATH}/collaboration`;

    // Append query parameters to the URL
    Object.entries(webhookConnectionParams)
      .filter(([_, value]) => value !== undefined && value !== null)
      .forEach(([key, value]) => {
        WS_LIVE_URL.searchParams.set(key, String(value));
      });

    // Construct realtime config
    return {
      url: WS_LIVE_URL.toString(),
    };
  } catch (error) {
    console.error("Error creating realtime config", error);
    return undefined;
  }
}

export const PageEditorBody = observer(function PageEditorBody(props: Props) {
  const {
    config,
    editorForwardRef,
    handleEditorReady,
    handleOpenNavigationPane,
    handlers,
    isNavigationPaneOpen,
    page,
    storeType,
    webhookConnectionParams,
    projectId,
    workspaceSlug,
    extendedEditorProps,
    isFetchingFallbackBinary,
    onCollaborationStateChange,
    customRealtimeEventHandlers,
  } = props;
  // refs
  const titleEditorRef = useRef<EditorTitleRefApi>(null);
  // store hooks
  const { config: instanceConfig } = useInstance();
  const { data: currentUser } = useUser();
  const { getWorkspaceBySlug } = useWorkspace();
  const { getUserDetails } = useMember();
  // derived values
  const {
    id: pageId,
    isContentEditable,
    editor: { editorRef, updateAssetsList },
    setSyncingStatus,
  } = page;
  const workspaceId = getWorkspaceBySlug(workspaceSlug)?.id ?? "";
  useFocusEmptyTitle({
    pageId,
    name: page.name,
    isEditable: isContentEditable,
    isSynced: page.isSyncingWithServer === "synced",
    titleRef: titleEditorRef,
  });
  // use editor mention
  const { fetchMentions } = useEditorMention({
    enableAdvancedMentions: true,
    searchEntity: handlers.fetchEntity,
  });
  // editor flaggings
  const { document: documentEditorExtensions } = useEditorFlagging({
    workspaceSlug,
    projectId,
    storeType,
  });
  // parse content
  const { getEditorMetaData } = useParseEditorContent({
    projectId,
    workspaceSlug,
  });
  // page filters
  const { fontSize, fontStyle, isFullWidth } = usePageFilters();
  // translation
  const { t } = useTranslation();
  // derived values
  const displayConfig: TDisplayConfig = useMemo(
    () => ({
      fontSize,
      fontStyle,
      wideLayout: isFullWidth,
    }),
    [fontSize, fontStyle, isFullWidth]
  );
  const childPagesHandler = useMemo(
    () => ({
      renderComponent: ({ depth }: { depth: number }) => (
        <PageChildPagesBlock depth={depth} page={page} storeType={storeType} />
      ),
    }),
    [page, storeType]
  );
  const pageAttachmentsHandler = useMemo(
    () => ({
      renderComponent: () => <PageAttachmentsBlock page={page} />,
    }),
    [page]
  );
  const queryBlockHandler = useMemo(
    () => ({
      renderComponent: (blockProps: TQueryBlockHandlerProps) => (
        <PageQueryBlock {...blockProps} page={page} storeType={storeType} />
      ),
    }),
    [page, storeType]
  );
  // On the draft: attempts are recorded only when approvals are off, otherwise it is a preview.
  const quizBlockHandler = useMemo(
    () => ({
      renderComponent: (blockProps: TQuizBlockHandlerProps) => <PageQuizBlock {...blockProps} page={page} />,
    }),
    [page]
  );
  const embedOrigins = instanceConfig?.external_embed_allowed_origins;
  const embedHandler = useMemo(
    () => ({
      // oxlint-disable-next-line no-shadow
      renderComponent: (props: TEmbedRenderProps) => <PageEmbedBlock {...props} />,
      canPreviewLink: (url: string) => {
        const viewerUrl = getSharePointEmbedUrl(url);
        return viewerUrl !== undefined && isOriginAllowed(new URL(viewerUrl).origin, embedOrigins);
      },
    }),
    [embedOrigins]
  );
  // A page can embed a work item from another project, so the node's own scope
  // wins and the page's scope only fills in what the node left out.
  const workItemEmbedHandler = useMemo(
    () => ({
      // oxlint-disable-next-line no-shadow
      renderComponent: (props: TWorkItemEmbedHandlerProps) => (
        <PageWorkItemEmbedBlock
          {...props}
          projectId={props.projectId ?? projectId}
          workspaceSlug={props.workspaceSlug ?? workspaceSlug}
        />
      ),
    }),
    [projectId, workspaceSlug]
  );
  // Diagram sources and previews are page attachments, which are project scoped,
  // so a page outside a project renders its diagrams without offering editing.
  const diagramHandler = useMemo(
    () =>
      projectId && pageId
        ? {
            // oxlint-disable-next-line no-shadow
            renderEditor: (props: TDiagramEditorProps) => (
              <PageDiagramEditor
                {...props}
                pageId={pageId}
                projectId={projectId}
                uploadPreview={config.fileHandler.upload}
                workspaceSlug={workspaceSlug}
              />
            ),
          }
        : undefined,
    [config.fileHandler.upload, pageId, projectId, workspaceSlug]
  );

  // Use the new hook to handle page events
  const { updatePageProperties } = useRealtimePageEvents({
    storeType,
    page,
    getUserDetails,
    handlers,
    customRealtimeEventHandlers,
  });
  useRealtimeServerEvents(editorRef, page.id, updatePageProperties);

  // Set syncing status when page changes and reset collaboration state
  useEffect(() => {
    setSyncingStatus("syncing");
    onCollaborationStateChange?.({
      stage: { kind: "connecting" },
      isServerSynced: false,
      isServerDisconnected: false,
      hasUnsyncedChanges: false,
    });
    // the page object outlives this editor, so a reopened page must not start as synced
    return () => setSyncingStatus("syncing");
  }, [pageId, setSyncingStatus, onCollaborationStateChange]);

  const aiHandler = useWritingAssistant({ workspaceId, workspaceSlug, projectId });

  const serverHandler: TServerHandler = useMemo(
    () => ({
      onStateChange: (state) => {
        // Pass full state to parent
        onCollaborationStateChange?.(state);

        // Map collaboration stage to UI syncing status
        // Stage → UI mapping: disconnected → error | synced → synced | all others → syncing
        // A sync timeout is still reconnecting. Its banner says the changes are not saved yet.
        if (isSyncTimeout(state)) {
          setSyncingStatus("syncing");
        } else if (state.stage.kind === "disconnected") {
          setSyncingStatus("error");
        } else if (state.stage.kind === "synced") {
          setSyncingStatus("synced");
        } else {
          // initial, connecting, awaiting-sync, reconnecting → show as syncing
          setSyncingStatus("syncing");
        }
      },
    }),
    [setSyncingStatus, onCollaborationStateChange]
  );

  const realtimeConfig = useMemo(() => buildRealtimeConfig(webhookConnectionParams), [webhookConnectionParams]);

  const userConfig = useMemo(
    () => ({
      id: currentUser?.id ?? "",
      name: currentUser?.display_name ?? "",
      color: hslToHex(generateRandomColor(currentUser?.id ?? "")),
    }),
    [currentUser?.display_name, currentUser?.id]
  );
  // presence, published by the editor's single collaboration connection
  const [collaborators, setCollaborators] = useState<TAwarenessUser[]>([]);

  const blockWidthClassName = cn(
    "mx-auto block w-full max-w-[720px] bg-transparent transition-all duration-200 ease-in-out",
    {
      "max-w-[1152px]": isFullWidth,
    }
  );

  const isPageLoading = pageId === undefined || !realtimeConfig;

  if (isPageLoading) return <PageContentLoader className={blockWidthClassName} />;

  return (
    <Row
      className="vertical-scrollbar relative scrollbar-md flex size-full flex-col overflow-x-hidden overflow-y-auto duration-200"
      variant={ERowVariant.HUGGING}
    >
      <div id="page-content-container" className="relative w-full flex-shrink-0">
        {/* table of content */}
        {!isNavigationPaneOpen && (
          <div className="page-summary-container absolute top-[64px] right-0 z-5 h-full">
            <div className="sticky top-[72px]">
              <div className="group/page-toc relative px-page-x">
                <button
                  type="button"
                  className="block max-h-[50vh] w-full cursor-pointer overflow-hidden text-left"
                  aria-label={t("page_navigation_pane.outline_floating_button")}
                  onClick={handleOpenNavigationPane}
                >
                  <PageContentBrowser className="overflow-y-auto" editorRef={editorRef} showOutline />
                </button>
                <div className="vertical-scrollbar pointer-events-none absolute top-0 right-0 scrollbar-sm max-h-[70vh] w-52 translate-x-1/2 overflow-y-scroll rounded-sm bg-surface-2 p-4 whitespace-nowrap opacity-0 transition-all duration-300 group-hover/page-toc:pointer-events-auto group-hover/page-toc:-translate-x-1/4 group-hover/page-toc:opacity-100">
                  <PageContentBrowser className="overflow-y-auto" editorRef={editorRef} />
                </div>
              </div>
            </div>
          </div>
        )}
        <div>
          <div className="page-header-container group/page-header">
            <div className={blockWidthClassName}>
              <PageEditorHeaderRoot page={page} projectId={projectId} collaborators={collaborators} />
            </div>
          </div>
          <CollaborativeDocumentEditorWithRef
            editable={isContentEditable}
            id={pageId}
            fileHandler={config.fileHandler}
            handleEditorReady={handleEditorReady}
            ref={editorForwardRef}
            titleRef={titleEditorRef}
            containerClassName="h-full p-0 pb-64"
            displayConfig={displayConfig}
            getEditorMetaData={getEditorMetaData}
            childPagesHandler={childPagesHandler}
            diagramHandler={diagramHandler}
            embedHandler={embedHandler}
            pageAttachmentsHandler={pageAttachmentsHandler}
            queryBlockHandler={queryBlockHandler}
            quizBlockHandler={quizBlockHandler}
            workItemEmbedHandler={workItemEmbedHandler}
            mentionHandler={{
              searchCallback: async (query) => {
                const res = await fetchMentions(query);
                if (!res) throw new Error("Failed in fetching mentions");
                return res;
              },
              // oxlint-disable-next-line no-shadow
              renderComponent: (props) => <EditorMentionsRoot {...props} />,
              getMentionedEntityDetails: (id: string) => ({ display_name: getUserDetails(id)?.display_name ?? "" }),
              currentUserId: currentUser?.id,
            }}
            updatePageProperties={updatePageProperties}
            realtimeConfig={realtimeConfig}
            serverHandler={serverHandler}
            user={userConfig}
            disabledExtensions={documentEditorExtensions.disabled}
            flaggedExtensions={documentEditorExtensions.flagged}
            aiHandler={aiHandler}
            onAssetChange={updateAssetsList}
            onCollaboratorsChange={setCollaborators}
            extendedEditorProps={extendedEditorProps}
            isFetchingFallbackBinary={isFetchingFallbackBinary}
          />
        </div>
      </div>
    </Row>
  );
});
