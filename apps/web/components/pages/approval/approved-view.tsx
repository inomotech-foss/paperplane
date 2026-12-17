/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useMemo } from "react";
import { observer } from "mobx-react";
import useSWR from "swr";
// plane imports
import type { TQuizBlockHandlerProps } from "@plane/editor";
import type { TPageVersion } from "@plane/types";
// components
import { PagesVersionEditor } from "@/components/pages/version/editor";
// hooks
import type { EPageStoreType } from "@/hooks/store";
// store
import type { TPageInstance } from "@/store/pages/base-page";
// local imports
import { PageMetadataWidget } from "../metadata";
import { PageQuizBlock } from "../quiz";

type Props = {
  page?: TPageInstance;
  approvedVersionId: string;
  fetchVersionDetails: (pageId: string, versionId: string) => Promise<TPageVersion | undefined>;
  pageId: string;
  storeType: EPageStoreType;
};

/**
 * The version in force, read-only, in place of the collaborative editor.
 *
 * It is a frozen version rather than a live document, rendered the way the version history
 * previews one, so readers never see someone's half-typed draft.
 */
export const PageApprovedVersionView = observer(function PageApprovedVersionView(props: Props) {
  const { page, approvedVersionId, fetchVersionDetails, pageId, storeType } = props;
  // shares its key with the version history, which caches versions by id
  const { data: versionDetails } = useSWR(`PAGE_VERSION_${approvedVersionId}`, () =>
    fetchVersionDetails(pageId, approvedVersionId)
  );
  // Readers confirm and take quizzes here: attempts are recorded against this version.
  const quizBlockHandler = useMemo(
    () =>
      page
        ? {
            renderComponent: (blockProps: TQuizBlockHandlerProps) => (
              <PageQuizBlock {...blockProps} page={page} versionId={approvedVersionId} />
            ),
          }
        : undefined,
    [approvedVersionId, page]
  );

  return (
    <div className="vertical-scrollbar scrollbar-sm size-full overflow-y-auto pt-8">
      {/* owner and classification as they were approved */}
      {page && versionDetails?.metadata_display && (
        <div className="mb-4 px-5 pl-15">
          <PageMetadataWidget page={page} versionMetadata={versionDetails.metadata_display} className="mt-0" />
        </div>
      )}
      <PagesVersionEditor
        activeVersion={approvedVersionId}
        storeType={storeType}
        versionDetails={versionDetails}
        quizBlockHandler={quizBlockHandler}
      />
    </div>
  );
});
