/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useCallback } from "react";
import { observer } from "mobx-react";
import { useRouter, useSearchParams } from "next/navigation";
// plane imports
import type { TPageVersion } from "@plane/types";
import { cn } from "@plane/utils";
// hooks
import { useQueryParams } from "@/hooks/use-query-params";
// plane web imports
import type { EPageStoreType } from "@/hooks/store";
// local imports
import {
  PAGE_NAVIGATION_PANE_VERSION_QUERY_PARAM,
  PAGE_NAVIGATION_PANE_WIDTH,
  getPaneCssWidth,
} from "../navigation-pane";
import type { TVersionEditorProps } from "./editor";
import { PAGE_VERSION_COMPARE_QUERY_PARAM } from "./compare";
import { PageVersionsMainContent } from "./main-content";
import type { TCurrentPageDocument, TInForceVersion } from "./main-content";

type Props = {
  editorComponent: React.FC<TVersionEditorProps>;
  fetchAllVersions: (pageId: string) => Promise<TPageVersion[] | undefined>;
  fetchVersionDetails: (pageId: string, versionId: string) => Promise<TPageVersion | undefined>;
  getCurrentDocument?: () => TCurrentPageDocument | undefined;
  handleRestore: (descriptionHTML: string) => Promise<void>;
  inForceVersion?: TInForceVersion | null;
  pageId: string;
  restoreEnabled: boolean;
  storeType: EPageStoreType;
};

export const PageVersionsOverlay = observer(function PageVersionsOverlay(props: Props) {
  const {
    editorComponent,
    fetchAllVersions,
    fetchVersionDetails,
    getCurrentDocument,
    handleRestore,
    inForceVersion,
    pageId,
    restoreEnabled,
    storeType,
  } = props;
  // navigation
  const router = useRouter();
  const searchParams = useSearchParams();
  // query params
  const { updateQueryParams } = useQueryParams();
  // derived values
  const activeVersion = searchParams.get(PAGE_NAVIGATION_PANE_VERSION_QUERY_PARAM);
  const isOpen = !!activeVersion;

  const handleClose = useCallback(() => {
    const updatedRoute = updateQueryParams({
      paramsToRemove: [PAGE_NAVIGATION_PANE_VERSION_QUERY_PARAM, PAGE_VERSION_COMPARE_QUERY_PARAM],
    });
    router.push(updatedRoute);
  }, [router, updateQueryParams]);

  return (
    <div
      className={cn(
        "pointer-events-none absolute inset-0 z-10 flex h-full overflow-hidden bg-surface-1 opacity-0 transition-opacity",
        {
          "pointer-events-auto opacity-100": isOpen,
        }
      )}
      style={{
        width: `calc(100% - ${getPaneCssWidth(PAGE_NAVIGATION_PANE_WIDTH)})`,
      }}
    >
      <PageVersionsMainContent
        activeVersion={activeVersion}
        editorComponent={editorComponent}
        fetchAllVersions={fetchAllVersions}
        fetchVersionDetails={fetchVersionDetails}
        getCurrentDocument={getCurrentDocument}
        handleClose={handleClose}
        handleRestore={handleRestore}
        inForceVersion={inForceVersion}
        pageId={pageId}
        restoreEnabled={restoreEnabled}
        storeType={storeType}
      />
    </div>
  );
});
