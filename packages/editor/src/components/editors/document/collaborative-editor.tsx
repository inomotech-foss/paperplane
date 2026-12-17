/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import React, { useEffect, useMemo } from "react";
// plane imports
import { cn } from "@plane/utils";
// components
import { PageRenderer } from "@/components/editors";
// constants
import { DEFAULT_DISPLAY_CONFIG } from "@/constants/config";
// contexts
import { CollaborationProvider, useCollaboration } from "@/contexts/collaboration-context";
// helpers
import { getEditorClassNames } from "@/helpers/common";
import { readField, readString } from "@plane/types";
// hooks
import { useCollaborativeEditor } from "@/hooks/use-collaborative-editor";
// types
import type { EditorRefApi, ICollaborativeDocumentEditorProps, TAwarenessUser } from "@/types";

// Inner component that has access to collaboration context
function CollaborativeDocumentEditorInner(props: ICollaborativeDocumentEditorProps) {
  const {
    aiHandler,
    bubbleMenuEnabled = true,
    childPagesHandler,
    containerClassName,
    diagramHandler,
    documentLoaderClassName,
    embedHandler,
    extensions = [],
    disabledExtensions,
    displayConfig = DEFAULT_DISPLAY_CONFIG,
    editable,
    editorClassName = "",
    editorProps,
    extendedEditorProps,
    fileHandler,
    flaggedExtensions,
    forwardedRef,
    getEditorMetaData,
    handleEditorReady,
    id,
    dragDropEnabled = true,
    isTouchDevice,
    mentionHandler,
    onAssetChange,
    onChange,
    onCollaboratorsChange,
    onEditorFocus,
    onTransaction,
    pageAttachmentsHandler,
    queryBlockHandler,
    quizBlockHandler,
    placeholder,
    tabIndex,
    user,
    extendedDocumentEditorProps,
    titleRef,
    updatePageProperties,
    isFetchingFallbackBinary,
    workItemEmbedHandler,
  } = props;

  // Get non-null provider from context
  const { provider, state, actions } = useCollaboration();

  // Publish awareness (presence) state upward, over the single existing connection
  useEffect(() => {
    const awareness = provider.awareness;
    if (!awareness) return;

    const updateCollaborators = () => {
      const peersById = new Map<string, TAwarenessUser>();
      awareness.getStates().forEach((awarenessState) => {
        const peer = readField(awarenessState, "user");
        const peerId = readString(peer, "id");
        if (peerId && peerId !== user.id) {
          peersById.set(peerId, {
            id: peerId,
            name: readString(peer, "name") ?? "",
            color: readString(peer, "color") ?? "",
          });
        }
      });
      onCollaboratorsChange?.(Array.from(peersById.values()));
    };

    updateCollaborators();
    awareness.on("change", updateCollaborators);

    return () => {
      awareness.off("change", updateCollaborators);
      onCollaboratorsChange?.([]);
    };
  }, [provider, user.id, onCollaboratorsChange]);

  // Editor initialization with guaranteed non-null provider
  const { editor, titleEditor } = useCollaborativeEditor({
    provider,
    childPagesHandler,
    diagramHandler,
    disabledExtensions,
    editable,
    editorClassName,
    editorProps,
    embedHandler,
    extendedEditorProps,
    extensions,
    fileHandler,
    flaggedExtensions,
    getEditorMetaData,
    forwardedRef,
    handleEditorReady,
    id,
    dragDropEnabled,
    isTouchDevice,
    mentionHandler,
    onAssetChange,
    onChange,
    onEditorFocus,
    onTransaction,
    pageAttachmentsHandler,
    queryBlockHandler,
    quizBlockHandler,
    placeholder,
    tabIndex,
    titleRef,
    updatePageProperties,
    user,
    workItemEmbedHandler,
    actions,
  });

  const editorContainerClassNames = getEditorClassNames({
    noBorder: true,
    borderOnFocus: false,
    containerClassName,
  });

  // Show loader ONLY when cache is known empty and server hasn't synced yet
  const shouldShowSyncLoader = state.isCacheReady && !state.hasCachedContent && !state.isServerSynced;
  const shouldWaitForFallbackBinary = isFetchingFallbackBinary && !state.hasCachedContent && state.isServerDisconnected;
  const isLoading = shouldShowSyncLoader || shouldWaitForFallbackBinary;

  // Gate content rendering on isDocReady to prevent empty editor flash
  const showContentSkeleton = !state.isDocReady;

  if (!editor || !titleEditor) return null;

  return (
    <>
      <div
        className={cn(
          "transition-opacity duration-200",
          showContentSkeleton && !isLoading && "pointer-events-none opacity-0"
        )}
      >
        <PageRenderer
          aiHandler={aiHandler}
          bubbleMenuEnabled={bubbleMenuEnabled}
          displayConfig={displayConfig}
          documentLoaderClassName={documentLoaderClassName}
          disabledExtensions={disabledExtensions}
          extendedDocumentEditorProps={extendedDocumentEditorProps}
          editor={editor}
          flaggedExtensions={flaggedExtensions}
          getEditorMetaData={getEditorMetaData}
          titleEditor={titleEditor}
          editorContainerClassName={cn(editorContainerClassNames, "document-editor")}
          extendedEditorProps={extendedEditorProps}
          id={id}
          isLoading={isLoading}
          isTouchDevice={!!isTouchDevice}
          tabIndex={tabIndex}
          provider={provider}
          state={state}
        />
      </div>
    </>
  );
}

// Outer component that provides collaboration context
function CollaborativeDocumentEditor(props: ICollaborativeDocumentEditorProps) {
  const { id, realtimeConfig, serverHandler, user } = props;

  // The live server only reads id and cookie. Other user fields must not reconnect the editor.
  const { id: userId, cookie } = user;
  const token = useMemo(() => JSON.stringify({ id: userId, cookie }), [userId, cookie]);

  return (
    <CollaborationProvider
      docId={id}
      serverUrl={realtimeConfig.url}
      authToken={token}
      onStateChange={serverHandler?.onStateChange}
    >
      <CollaborativeDocumentEditorInner {...props} />
    </CollaborationProvider>
  );
}

const CollaborativeDocumentEditorWithRef = React.forwardRef(function CollaborativeDocumentEditorWithRef(
  props: ICollaborativeDocumentEditorProps,
  ref: React.ForwardedRef<EditorRefApi>
) {
  return <CollaborativeDocumentEditor key={props.id} {...props} forwardedRef={ref} />;
});

CollaborativeDocumentEditorWithRef.displayName = "CollaborativeDocumentEditorWithRef";

export { CollaborativeDocumentEditorWithRef };
