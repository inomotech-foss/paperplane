# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from pathlib import Path

import pytest

from plane.utils.content_validator import _compute_html_sanitization_diff, validate_html_content

# One block per editor node/mark that renders custom tags or attributes, using
# the markup the editor actually emits. The sanitiser must round-trip all of it:
# anything stripped here is silently lost on every page and work-item write.
EDITOR_DOCUMENT = """
<h2 id="c9b2b1e0-0000-4000-8000-000000000001">Heading</h2>
<p style="text-align: center">Aligned</p>
<p><span data-comment-thread-id="c9b2b1e0-0000-4000-8000-000000000002"
   data-comment-resolved="true" class="comment-mark">commented</span></p>
<ul data-type="taskList">
  <li data-checked="true" data-type="taskItem">
    <label><input type="checkbox" checked><span></span></label>
    <div><p>done</p></div>
  </li>
</ul>
<table>
  <colgroup><col style="width: 150px"><col></colgroup>
  <tbody>
    <tr>
      <th colspan="1" rowspan="1" colwidth="150" background="#ff0000">H</th>
      <td colspan="1" rowspan="1" background="#00ff00" textColor="#000000">C</td>
    </tr>
  </tbody>
</table>
<image-component id="c9b2b1e0-0000-4000-8000-000000000003" src="asset-id" width="35%"
  height="auto" aspectratio="1.5" alignment="center"></image-component>
<mention-component id="c9b2b1e0-0000-4000-8000-000000000004"
  entity_identifier="c9b2b1e0-0000-4000-8000-000000000005"
  entity_name="user_mention" author="c9b2b1e0-0000-4000-8000-00000000000a"></mention-component>
<issue-embed-component id="c9b2b1e0-0000-4000-8000-000000000006"
  entity_identifier="c9b2b1e0-0000-4000-8000-000000000007"
  project_identifier="c9b2b1e0-0000-4000-8000-000000000008"
  workspace_identifier="c9b2b1e0-0000-4000-8000-000000000009"
  entity_name="issue_embed"></issue-embed-component>
<div class="callout-component" data-block-type="callout-component" data-logo-in-use="emoji"
  data-emoji-unicode="128512" data-emoji-url="https://cdn.test/e.png" data-icon-name="Info"
  data-icon-color="#3f76ff" data-background="#ffffff"><p>callout</p></div>
<pre language="python"><code language="python" spellcheck="false">x = 1</code></pre>
<p><span data-text-color="red" data-background-color="blue">coloured</span></p>
<p>Jump target<anchor-component name="section-1" id="section-1" data-anchor="section-1"></anchor-component></p>
<toc-component min-level="2" max-level="5"></toc-component>
<child-pages-component depth="10"></child-pages-component>
<diagram-component asset_id="0d1f8f0c-1a4e-4a1d-9f6d-3f6f2a0b6c11"
  preview_asset_id="4a2f2e21-9f2b-4a2f-8f66-2c5b1d0e7a22" width="1872" height="982"
  title="Process map.drawio"></diagram-component>
<blockquote><p>quote</p></blockquote>
<p><code spellcheck="false">inline</code></p>
"""


@pytest.mark.unit
class TestEditorHTMLRoundTrip:
    """The allowlist is hand-maintained and drifts behind the editor schema.

    nh3 has no data-* wildcard, so a node or attribute added to the editor and
    not mirrored here is dropped on write with no error.
    """

    def test_editor_document_survives_sanitisation(self):
        is_valid, error, clean = validate_html_content(EDITOR_DOCUMENT)

        assert is_valid, error
        diff = _compute_html_sanitization_diff(EDITOR_DOCUMENT, clean)
        assert diff["removed_tags"] == {}, f"sanitiser dropped tags: {diff['removed_tags']}"
        assert diff["removed_attributes"] == {}, f"sanitiser dropped attributes: {diff['removed_attributes']}"

    def test_relative_and_fragment_hrefs_survive(self):
        """Internal page links and in-page anchors must not be rewritten away."""
        html = '<p><a href="/workspace/projects/1/pages/2/">page</a> <a href="#heading-id">anchor</a></p>'

        _, _, clean = validate_html_content(html)

        assert 'href="/workspace/projects/1/pages/2/"' in clean
        assert 'href="#heading-id"' in clean


# Exact output of the document editor's generateHTML for every node and mark, with realistic attributes.
GENERATED_EDITOR_DOCUMENT = (Path(__file__).parent / "fixtures" / "editor_document.html").read_text()


@pytest.mark.unit
class TestGeneratedEditorHTML:
    def test_survives_unchanged(self):
        is_valid, error, clean = validate_html_content(GENERATED_EDITOR_DOCUMENT)

        assert is_valid, error
        assert clean == GENERATED_EDITOR_DOCUMENT

    @pytest.mark.parametrize(
        "html",
        [
            GENERATED_EDITOR_DOCUMENT,
            '<p onclick="x()">a</p><script>b</script>',
            '<a href="https://e.com" rel="opener">x</a>',
            '<pre><code class="language-python">\n\nx = 1\n</code></pre>',
        ],
    )
    def test_a_second_pass_changes_nothing(self, html):
        _, _, once = validate_html_content(html)
        _, _, twice = validate_html_content(once)

        assert twice == once

    @pytest.mark.parametrize(
        "html",
        [
            '<pre><code class="language-python">\n\nx = 1\n</code></pre>',
            '<image-component src="c9b2b1e0" alt="<pre>\n" title="<pre>\nx"></image-component>',
            '<math-block-component latex="<pre>\n\\frac{a}{b}"></math-block-component>',
        ],
    )
    def test_newlines_inside_code_and_attributes_survive(self, html):
        _, _, clean = validate_html_content(html)

        assert clean == html

    def test_links_get_the_editor_rel(self):
        _, _, clean = validate_html_content('<a rel="opener" href="https://e.com">x</a><a href="/p">y</a>')

        assert clean == (
            '<a rel="noopener noreferrer nofollow" href="https://e.com">x</a>'
            '<a href="/p" rel="noopener noreferrer nofollow">y</a>'
        )


@pytest.mark.unit
class TestScriptStripping:
    @pytest.mark.parametrize(
        "html",
        [
            "<p>ok</p><script>alert(1)</script>",
            '<p><img src="x" onerror="alert(1)"></p>',
            '<p><a href="javascript:alert(1)">x</a></p>',
            '<iframe src="https://evil.test"></iframe>',
        ],
    )
    def test_dangerous_content_is_removed(self, html):
        _, _, clean = validate_html_content(html)

        assert "script" not in clean
        assert "onerror" not in clean
        assert "javascript:" not in clean
        assert "iframe" not in clean


@pytest.mark.unit
class TestQuizBlocks:
    """Questions and options are content; the answer key is not, so nothing in the HTML may carry it."""

    QUIZ = (
        '<quiz-block-component data-id="b1" pass-mark="8"><p>Intro</p>'
        '<quiz-question-component data-id="q1"><p>Q</p>'
        '<quiz-option-component data-id="o1"><p>A</p></quiz-option-component>'
        '<quiz-option-component data-id="o2"><p>B</p></quiz-option-component>'
        "</quiz-question-component></quiz-block-component>"
    )

    def test_quiz_tags_ids_and_pass_mark_survive(self):
        _, _, clean = validate_html_content(self.QUIZ)

        assert clean == self.QUIZ

    def test_a_pasted_answer_key_is_stripped(self):
        html = self.QUIZ.replace('data-id="o2"', 'data-id="o2" data-correct="true" correct="true"')

        _, _, clean = validate_html_content(html)

        assert "correct" not in clean
        assert 'data-id="o2"' in clean
