/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import * as Y from "yjs";

import {
  UNKNOWN_DOCUMENT_GENERATION,
  createDocumentGenerationMessage,
  declaredDocumentGeneration,
  parseDocumentGeneration,
  readDocumentGenerationMessage,
  setDocumentGeneration,
} from "@/helpers/document-generation";
import {
  getAllDocumentFormatsFromDocumentEditorBinaryData,
  getBinaryDataFromDocumentEditorHTMLString,
} from "@/helpers/yjs-utils";

describe("document generations", () => {
  it("declares nothing for an empty document and unknown for state of no known generation", () => {
    const doc = new Y.Doc();
    expect(declaredDocumentGeneration(doc)).toBeNull();

    doc.getXmlFragment("default").push([new Y.XmlElement("paragraph")]);
    expect(declaredDocumentGeneration(doc)).toBe(UNKNOWN_DOCUMENT_GENERATION);

    setDocumentGeneration(doc, 4);
    expect(declaredDocumentGeneration(doc)).toBe(4);
  });

  it.each([
    ["3", 3],
    [0, 0],
    [" 12 ", 12],
    ["", null],
    ["-1", null],
    ["1.5", null],
    [null, null],
    [undefined, null],
  ])("reads %j as %j", (value, expected) => {
    expect(parseDocumentGeneration(value)).toBe(expected);
  });

  it("reads only well-formed generation messages", () => {
    expect(readDocumentGenerationMessage(createDocumentGenerationMessage("document_replaced", 2))).toEqual({
      type: "document_replaced",
      generation: 2,
    });
    expect(readDocumentGenerationMessage(createDocumentGenerationMessage("document_generation", 0))).toEqual({
      type: "document_generation",
      generation: 0,
    });
    expect(readDocumentGenerationMessage("not json")).toBeNull();
    expect(readDocumentGenerationMessage(JSON.stringify({ type: "force_close", code: 4001 }))).toBeNull();
    expect(readDocumentGenerationMessage(JSON.stringify({ type: "document_replaced", generation: -3 }))).toBeNull();
  });
});

describe("building a page document from its HTML with a fixed client", () => {
  const html = "<h2>Scope</h2><p>Applies to all staff.</p>";

  it("gives the same bytes every time, so two servers build the same document", () => {
    const first = getBinaryDataFromDocumentEditorHTMLString(html, "Policy", { clientID: 7 });
    const second = getBinaryDataFromDocumentEditorHTMLString(html, "Policy", { clientID: 7 });
    expect(first).toEqual(second);

    // merging both copies does not duplicate the body
    const doc = new Y.Doc();
    Y.applyUpdate(doc, first);
    Y.applyUpdate(doc, second);
    const { contentHTML } = getAllDocumentFormatsFromDocumentEditorBinaryData(Y.encodeStateAsUpdate(doc), true);
    expect(contentHTML.split("Applies to all staff.")).toHaveLength(2);
    expect(doc.getXmlFragment("title").toJSON()).toContain("Policy");
  });

  it("holds the same body as a document built without a fixed client", () => {
    const fixed = getAllDocumentFormatsFromDocumentEditorBinaryData(
      getBinaryDataFromDocumentEditorHTMLString(html, "Policy", { clientID: 7 }),
      true
    );
    const random = getAllDocumentFormatsFromDocumentEditorBinaryData(
      getBinaryDataFromDocumentEditorHTMLString(html, "Policy"),
      true
    );
    expect(fixed.contentHTML).toBe(random.contentHTML);
  });
});
