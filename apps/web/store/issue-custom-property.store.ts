/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { set, sortBy } from "lodash-es";
import { action, makeObservable, observable, runInAction } from "mobx";
import { computedFn } from "mobx-utils";
// types
import type {
  TIssueCustomProperty,
  TIssueCustomPropertyOption,
  TIssueCustomPropertyValue,
  TIssueCustomPropertyValueMap,
} from "@plane/types";
import { propertyAppliesToType } from "@plane/types";
// services
import { IssueCustomPropertyService, IssueService } from "@/services/issue";
import type {
  TPropertyCreateBody,
  TPropertyOptionCreateBody,
  TPropertyOptionUpdateBody,
  TPropertyUpdateBody,
} from "@/services/issue";
// store
import type { CoreRootStore } from "./root.store";

export interface IIssueCustomPropertyStore {
  // observables
  propertyMap: Record<string, TIssueCustomProperty>;
  issueValuesMap: Record<string, TIssueCustomPropertyValueMap>;
  // computed actions
  getProjectProperties: (projectId: string | undefined | null) => TIssueCustomProperty[];
  getActiveProjectProperties: (projectId: string | undefined | null) => TIssueCustomProperty[];
  getActiveProjectPropertiesForType: (
    projectId: string | undefined | null,
    issueTypeId: string | undefined | null
  ) => TIssueCustomProperty[];
  getPropertyById: (propertyId: string) => TIssueCustomProperty | null;
  getIssueValues: (issueId: string) => TIssueCustomPropertyValueMap | undefined;
  getIssueValue: (issueId: string, propertyId: string) => TIssueCustomPropertyValue | undefined;
  /** The work item a derived value on a work item was taken from; null for roll-ups. */
  getDerivedSource: (issueId: string, propertyId: string) => { source_issue_id: string | null } | undefined;
  /** Whether the project has properties whose values come from the hierarchy. */
  hasDerivedProperties: (projectId: string | undefined | null) => boolean;
  /**
   * Refetch the values of all work items of a project, after a change that can move
   * derived values elsewhere in the tree (a parent, a date, a source value).
   */
  refreshDerivedValues: (workspaceSlug: string, projectId: string) => void;
  /** Load work items that property values refer to, so their names can be shown. */
  ensureWorkItemsLoaded: (workspaceSlug: string, projectId: string, issueIds: string[]) => void;
  // fetch actions
  fetchProjectProperties: (workspaceSlug: string, projectId: string) => Promise<TIssueCustomProperty[]>;
  fetchBulkValues: (workspaceSlug: string, projectId: string) => Promise<void>;
  fetchIssueValues: (workspaceSlug: string, projectId: string, issueId: string) => Promise<void>;
  /** Fetches the values of some work items of a project, e.g. the children shown in a table. */
  fetchValuesForIssues: (workspaceSlug: string, projectId: string, issueIds: string[]) => Promise<void>;
  // crud actions
  createProperty: (
    workspaceSlug: string,
    projectId: string,
    data: TPropertyCreateBody
  ) => Promise<TIssueCustomProperty>;
  updateProperty: (
    workspaceSlug: string,
    projectId: string,
    propertyId: string,
    data: TPropertyUpdateBody
  ) => Promise<TIssueCustomProperty>;
  deleteProperty: (workspaceSlug: string, projectId: string, propertyId: string) => Promise<void>;
  createOption: (
    workspaceSlug: string,
    projectId: string,
    propertyId: string,
    data: TPropertyOptionCreateBody
  ) => Promise<TIssueCustomPropertyOption>;
  updateOption: (
    workspaceSlug: string,
    projectId: string,
    propertyId: string,
    optionId: string,
    data: TPropertyOptionUpdateBody
  ) => Promise<TIssueCustomPropertyOption>;
  deleteOption: (workspaceSlug: string, projectId: string, propertyId: string, optionId: string) => Promise<void>;
  // value actions
  updateIssueValues: (
    workspaceSlug: string,
    projectId: string,
    issueId: string,
    data: TIssueCustomPropertyValueMap
  ) => Promise<void>;
}

export class IssueCustomPropertyStore implements IIssueCustomPropertyStore {
  // observables
  propertyMap: Record<string, TIssueCustomProperty> = {};
  issueValuesMap: Record<string, TIssueCustomPropertyValueMap> = {};
  derivedSourcesMap: Record<string, Record<string, { source_issue_id: string | null }>> = {};
  // pending refreshes and work item loads, so bursts of changes cost one request
  private refreshTimers: Record<string, ReturnType<typeof setTimeout>> = {};
  private requestedWorkItemIds = new Set<string>();
  private workItemQueue: Record<string, Set<string>> = {};
  private workItemTimers: Record<string, ReturnType<typeof setTimeout>> = {};
  // root store
  rootStore;
  // services
  customPropertyService;
  issueService;

  constructor(_rootStore: CoreRootStore) {
    makeObservable(this, {
      propertyMap: observable,
      issueValuesMap: observable,
      derivedSourcesMap: observable,
      fetchProjectProperties: action,
      fetchBulkValues: action,
      fetchIssueValues: action,
      fetchValuesForIssues: action,
      createProperty: action,
      updateProperty: action,
      deleteProperty: action,
      createOption: action,
      updateOption: action,
      deleteOption: action,
      updateIssueValues: action,
    });

    this.rootStore = _rootStore;
    this.customPropertyService = new IssueCustomPropertyService();
    this.issueService = new IssueService();
  }

  /**
   * Returns all custom properties of a project ordered by sort order. Whether the list is complete is the
   * query's concern, see `useProjectCustomProperties`.
   */
  getProjectProperties = computedFn((projectId: string | undefined | null) => {
    if (!projectId) return [];
    return sortBy(
      Object.values(this.propertyMap).filter((property) => property.project === projectId),
      "sort_order"
    );
  });

  /**
   * Returns the active (non-deactivated) custom properties of a project.
   */
  getActiveProjectProperties = computedFn((projectId: string | undefined | null) =>
    this.getProjectProperties(projectId).filter((property) => property.is_active)
  );

  /**
   * Returns the active custom properties of a project that apply to the given
   * work item type: unscoped properties (no `issue_types`) plus properties
   * scoped to that type.
   */
  getActiveProjectPropertiesForType = computedFn(
    (projectId: string | undefined | null, issueTypeId: string | undefined | null) =>
      this.getActiveProjectProperties(projectId).filter((property) => propertyAppliesToType(property, issueTypeId))
  );

  getPropertyById = computedFn(
    (propertyId: string): TIssueCustomProperty | null => this.propertyMap?.[propertyId] || null
  );

  /**
   * Returns the `{property_id: value}` map of a work item.
   */
  getIssueValues = computedFn((issueId: string) => this.issueValuesMap?.[issueId]);

  getIssueValue = computedFn((issueId: string, propertyId: string) => this.issueValuesMap?.[issueId]?.[propertyId]);

  getDerivedSource = computedFn(
    (issueId: string, propertyId: string) => this.derivedSourcesMap?.[issueId]?.[propertyId]
  );

  hasDerivedProperties = computedFn((projectId: string | undefined | null) =>
    this.getProjectProperties(projectId).some((property) => property.derivation !== "NONE")
  );

  refreshDerivedValues = (workspaceSlug: string, projectId: string) => {
    if (!this.hasDerivedProperties(projectId)) return;
    clearTimeout(this.refreshTimers[projectId]);
    this.refreshTimers[projectId] = setTimeout(() => {
      delete this.refreshTimers[projectId];
      void this.fetchBulkValues(workspaceSlug, projectId).catch(() => undefined);
    }, 300);
  };

  ensureWorkItemsLoaded = (workspaceSlug: string, projectId: string, issueIds: string[]) => {
    const getIssueById = this.rootStore.issue.issues.getIssueById;
    const missing = issueIds.filter((issueId) => !getIssueById(issueId) && !this.requestedWorkItemIds.has(issueId));
    if (missing.length === 0) return;
    missing.forEach((issueId) => this.requestedWorkItemIds.add(issueId));
    // collect the ids asked for while rows render and load them in one request per project
    const key = `${workspaceSlug}/${projectId}`;
    const queue = (this.workItemQueue[key] ??= new Set());
    missing.forEach((issueId) => queue.add(issueId));
    if (this.workItemTimers[key]) return;
    this.workItemTimers[key] = setTimeout(() => {
      delete this.workItemTimers[key];
      const ids = [...(this.workItemQueue[key] ?? [])];
      delete this.workItemQueue[key];
      void this.issueService
        .retrieveIssues(workspaceSlug, projectId, ids)
        .then((issues) => this.rootStore.issue.issues.addIssue(issues))
        .catch(() => ids.forEach((issueId) => this.requestedWorkItemIds.delete(issueId)));
    }, 50);
  };

  /**
   * Fetches all custom properties (with their options) of a project.
   */
  fetchProjectProperties = async (workspaceSlug: string, projectId: string) =>
    await this.customPropertyService.getProjectProperties(workspaceSlug, projectId).then((response) => {
      runInAction(() => {
        // Drop stale properties of the project before applying the fresh list
        Object.values(this.propertyMap).forEach((property) => {
          if (property.project === projectId && !response.some((fetched) => fetched.id === property.id))
            delete this.propertyMap[property.id];
        });
        response.forEach((property) => {
          set(this.propertyMap, [property.id], property);
        });
      });
      return response;
    });

  /**
   * Fetches the custom property values of all work items of a project in one
   * call so views can render custom fields without per-item requests.
   */
  fetchBulkValues = async (workspaceSlug: string, projectId: string) =>
    await this.customPropertyService.getBulkValues(workspaceSlug, projectId).then((response) => {
      runInAction(() => {
        Object.entries(response).forEach(([issueId, values]) => {
          set(this.issueValuesMap, [issueId], values);
        });
      });
    });

  fetchValuesForIssues = async (workspaceSlug: string, projectId: string, issueIds: string[]) => {
    if (issueIds.length === 0) return;
    const response = await this.customPropertyService.getBulkValues(workspaceSlug, projectId, issueIds);
    runInAction(() => {
      // a work item without values is missing from the response: record that it has none
      issueIds.forEach((issueId) => set(this.issueValuesMap, [issueId], response[issueId] ?? {}));
    });
  };

  /**
   * Fetches the custom property values of a single work item.
   */
  fetchIssueValues = async (workspaceSlug: string, projectId: string, issueId: string) =>
    await this.customPropertyService.getIssueValues(workspaceSlug, projectId, issueId).then((response) => {
      runInAction(() => {
        set(this.issueValuesMap, [issueId], response.values);
        set(this.derivedSourcesMap, [issueId], response.derived ?? {});
      });
    });

  createProperty = async (workspaceSlug: string, projectId: string, data: TPropertyCreateBody) =>
    await this.customPropertyService.createProperty(workspaceSlug, projectId, data).then((response) => {
      runInAction(() => {
        set(this.propertyMap, [response.id], response);
      });
      this.refreshDerivedValues(workspaceSlug, projectId);
      return response;
    });

  updateProperty = async (workspaceSlug: string, projectId: string, propertyId: string, data: TPropertyUpdateBody) => {
    const originalProperty = this.propertyMap[propertyId];
    try {
      runInAction(() => {
        set(this.propertyMap, [propertyId], { ...originalProperty, ...data });
      });
      const response = await this.customPropertyService.patchProperty(workspaceSlug, projectId, propertyId, data);
      runInAction(() => {
        set(this.propertyMap, [propertyId], response);
      });
      if (originalProperty?.derivation !== "NONE" || response.derivation !== "NONE")
        void this.fetchBulkValues(workspaceSlug, projectId).catch(() => undefined);
      return response;
    } catch (error) {
      runInAction(() => {
        set(this.propertyMap, [propertyId], originalProperty);
      });
      throw error;
    }
  };

  deleteProperty = async (workspaceSlug: string, projectId: string, propertyId: string) => {
    if (!this.propertyMap[propertyId]) return;
    await this.customPropertyService.deleteProperty(workspaceSlug, projectId, propertyId).then(() => {
      runInAction(() => {
        delete this.propertyMap[propertyId];
      });
    });
  };

  createOption = async (
    workspaceSlug: string,
    projectId: string,
    propertyId: string,
    data: TPropertyOptionCreateBody
  ) =>
    await this.customPropertyService.createOption(workspaceSlug, projectId, propertyId, data).then((response) => {
      runInAction(() => {
        const property = this.propertyMap[propertyId];
        if (property) set(this.propertyMap, [propertyId, "options"], [...property.options, response]);
      });
      return response;
    });

  updateOption = async (
    workspaceSlug: string,
    projectId: string,
    propertyId: string,
    optionId: string,
    data: TPropertyOptionUpdateBody
  ) => {
    const property = this.propertyMap[propertyId];
    const originalOptions = property?.options;
    try {
      if (property)
        runInAction(() => {
          set(
            this.propertyMap,
            [propertyId, "options"],
            property.options.map((option) => (option.id === optionId ? { ...option, ...data } : option))
          );
        });
      return await this.customPropertyService.patchOption(workspaceSlug, projectId, propertyId, optionId, data);
    } catch (error) {
      if (property && originalOptions)
        runInAction(() => {
          set(this.propertyMap, [propertyId, "options"], originalOptions);
        });
      throw error;
    }
  };

  deleteOption = async (workspaceSlug: string, projectId: string, propertyId: string, optionId: string) => {
    await this.customPropertyService.deleteOption(workspaceSlug, projectId, propertyId, optionId).then(() => {
      runInAction(() => {
        const property = this.propertyMap[propertyId];
        if (property)
          set(
            this.propertyMap,
            [propertyId, "options"],
            property.options.filter((option) => option.id !== optionId)
          );
      });
    });
  };

  /**
   * Replaces the values of the listed properties on a work item. Applies the
   * change optimistically and reverts on error.
   */
  updateIssueValues = async (
    workspaceSlug: string,
    projectId: string,
    issueId: string,
    data: TIssueCustomPropertyValueMap
  ) => {
    const originalValues = this.issueValuesMap[issueId];
    try {
      runInAction(() => {
        set(this.issueValuesMap, [issueId], { ...originalValues, ...data });
      });
      const response = await this.customPropertyService.updateIssueValues(workspaceSlug, projectId, issueId, data);
      runInAction(() => {
        set(this.issueValuesMap, [issueId], response.values);
        set(this.derivedSourcesMap, [issueId], response.derived ?? {});
      });
      // inherited and rolled-up values of other work items may have changed with this one
      this.refreshDerivedValues(workspaceSlug, projectId);
    } catch (error) {
      runInAction(() => {
        set(this.issueValuesMap, [issueId], originalValues);
      });
      throw error;
    }
  };
}
