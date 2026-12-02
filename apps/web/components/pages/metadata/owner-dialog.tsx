/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
import useSWR from "swr";
// plane imports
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
import { Field } from "@makeplane/propel/components/field";
import { Input, InputGroup } from "@makeplane/propel/components/input";
import { Tab, Tabs, TabsList, TabsPanel } from "@makeplane/propel/components/tabs";
import { setToast } from "@plane/blocks/toast";
import { ApiError } from "@plane/services";
import type { TPageMetadataDisplay, TPageOwnerKind } from "@plane/types";
import { cn } from "@plane/utils";
// components
import { MemberSelect } from "@/components/dropdowns/member/member-select";
// services
import { PageQueryService } from "@/services/page";
import type { TPageMetadataUpdate } from "@/services/page";

const pageQueryService = new PageQueryService();

type TOwner = TPageMetadataDisplay["owner"];

type Props = {
  open: boolean;
  owner: TOwner;
  workspaceSlug: string;
  projectId: string;
  /** The page being edited, so it is not offered as its own owner. */
  pageId: string;
  onSave: (owner: TPageMetadataUpdate["owner"]) => Promise<unknown>;
  onClose: () => void;
};

const errorMessage = (error: unknown) => (error instanceof ApiError && error.error) || "Please try again.";

type FormProps = Omit<Props, "open">;

/** Mounted fresh each time the dialog opens, so its state starts from the current owner. */
const OwnerForm = observer(function OwnerForm(props: FormProps) {
  const { owner, workspaceSlug, projectId, pageId, onSave, onClose } = props;
  const [kind, setKind] = useState<TPageOwnerKind>(owner?.kind ?? "page");
  const [memberId, setMemberId] = useState<string | null>(owner?.kind === "member" ? owner.id : null);
  const [ownerPage, setOwnerPage] = useState<{ id: string; name: string } | null>(
    owner?.kind === "page" && owner.id ? { id: owner.id, name: owner.name } : null
  );
  const [text, setText] = useState(owner?.kind === "text" ? owner.text : "");
  const [search, setSearch] = useState("");
  const [isSaving, setIsSaving] = useState(false);

  const { data: pages } = useSWR(
    kind === "page" ? ["PAGE_OWNER_SEARCH", projectId, search] : null,
    () =>
      pageQueryService.queryPages(workspaceSlug, {
        // without a search term, the pages edited last
        kind: search.trim() ? "search" : "recent",
        scope: "project",
        project_id: projectId,
        search: search.trim() || undefined,
        limit: 20,
      }),
    { keepPreviousData: true }
  );

  const value = (): TPageMetadataUpdate["owner"] | undefined => {
    if (kind === "member") return memberId ? { kind, id: memberId } : undefined;
    if (kind === "page") return ownerPage ? { kind, id: ownerPage.id } : undefined;
    return text.trim() ? { kind, text: text.trim() } : undefined;
  };

  const save = async (next: TPageMetadataUpdate["owner"]) => {
    setIsSaving(true);
    try {
      await onSave(next);
      onClose();
    } catch (error) {
      setToast({ type: "error", title: "Could not change the owner.", message: errorMessage(error) });
    } finally {
      setIsSaving(false);
    }
  };

  const next = value();

  return (
    <form
      className="flex min-h-0 flex-1 flex-col"
      onSubmit={(event) => {
        event.preventDefault();
        if (next) void save(next);
      }}
    >
      <DialogMain>
        <DialogHeader>
          <DialogHeading>
            <DialogTitle>Document owner</DialogTitle>
          </DialogHeading>
        </DialogHeader>
        <DialogBody tabIndex={0}>
          <p className="mb-3 text-13 text-secondary">
            Owner and classification are part of the page. Changing them needs a new approval.
          </p>
          <Tabs
            variant="contained"
            stretch="full"
            defaultValue={kind}
            onValueChange={(tab: string) => {
              if (tab === "member" || tab === "page" || tab === "text") setKind(tab);
            }}
          >
            <TabsList>
              <Tab value="page" label="Role page" />
              <Tab value="member" label="Person" />
              <Tab value="text" label="Text" />
            </TabsList>
            <TabsPanel value="page">
              <div className="mt-3 space-y-2">
                <Field name="page-search">
                  <InputGroup size="md">
                    <Input
                      size="md"
                      name="page-search"
                      placeholder="Search pages, e.g. Security officer"
                      aria-label="Search pages"
                      value={search}
                      onChange={(event) => setSearch(event.target.value)}
                    />
                  </InputGroup>
                </Field>
                <ul className="max-h-60 overflow-y-auto rounded-sm border border-subtle-1">
                  {(pages ?? [])
                    .filter((candidate) => candidate.id !== pageId)
                    .map((candidate) => (
                      <li key={candidate.id}>
                        <button
                          type="button"
                          className={cn("w-full truncate px-3 py-1.5 text-left text-13 hover:bg-layer-1", {
                            "bg-layer-1 font-medium": ownerPage?.id === candidate.id,
                          })}
                          onClick={() => setOwnerPage({ id: candidate.id, name: candidate.name })}
                        >
                          {candidate.name || "Untitled"}
                        </button>
                      </li>
                    ))}
                  {pages && pages.length === 0 && <li className="px-3 py-1.5 text-13 text-tertiary">No pages found</li>}
                </ul>
                {ownerPage && <p className="text-13 text-secondary">Selected: {ownerPage.name}</p>}
              </div>
            </TabsPanel>
            <TabsPanel value="member">
              <div className="mt-3">
                <MemberSelect
                  projectId={projectId}
                  value={memberId}
                  onChange={(id) => setMemberId(id || null)}
                  variant="select-md"
                  placeholder="Choose a person"
                />
              </div>
            </TabsPanel>
            <TabsPanel value="text">
              <div className="mt-3">
                <Field name="owner-text">
                  <InputGroup size="md">
                    <Input
                      size="md"
                      name="owner-text"
                      maxLength={255}
                      placeholder="e.g. Quality and environment officer"
                      aria-label="Owner"
                      value={text}
                      onChange={(event) => setText(event.target.value)}
                    />
                  </InputGroup>
                </Field>
              </div>
            </TabsPanel>
          </Tabs>
        </DialogBody>
      </DialogMain>
      <DialogActions>
        {owner && (
          <Button
            variant="secondary"
            size="md"
            stretch="auto"
            label="Remove owner"
            disabled={isSaving}
            onClick={() => void save(null)}
          />
        )}
        <Button variant="secondary" size="md" stretch="auto" onClick={onClose} label="Cancel" />
        <Button
          variant="primary"
          size="md"
          stretch="auto"
          type="submit"
          disabled={!next}
          loading={isSaving}
          label="Save"
        />
      </DialogActions>
    </form>
  );
});

/** Picks the page's owner: a role page, a person, or a name in words. */
export const PageOwnerDialog = observer(function PageOwnerDialog(props: Props) {
  const { open, onClose, ...rest } = props;

  return (
    <Dialog
      open={open}
      onOpenChange={(isOpen) => {
        if (!isOpen) onClose();
      }}
    >
      <DialogContent size="md">{open && <OwnerForm {...rest} onClose={onClose} />}</DialogContent>
    </Dialog>
  );
});
