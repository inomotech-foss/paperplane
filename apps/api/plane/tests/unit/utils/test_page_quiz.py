# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Reading acknowledgement and quiz blocks out of a page body, giving them ids and marking answers."""

from types import SimpleNamespace

import pytest

from plane.utils import page_quiz
from plane.utils.page_quiz import QuizError


def option(option_id):
    return f'<quiz-option-component data-id="{option_id}"><p>{option_id}</p></quiz-option-component>'


def question(question_id, options):
    choices = "".join(map(option, options))
    return f'<quiz-question-component data-id="{question_id}"><p>{question_id}?</p>{choices}</quiz-question-component>'


def quiz(block_id="b1", questions=10, pass_mark="8"):
    mark = f' pass-mark="{pass_mark}"' if pass_mark is not None else ""
    body = "".join(question(f"q{n}", [f"q{n}a", f"q{n}b", f"q{n}c", f"q{n}d"]) for n in range(1, questions + 1))
    return f'<quiz-block-component data-id="{block_id}"{mark}><p>Answer all.</p>{body}</quiz-block-component>'


KEY = SimpleNamespace(answers={f"q{n}": f"q{n}a" for n in range(1, 11)})


def answers(wrong=0):
    return {f"q{n}": (f"q{n}b" if n <= wrong else f"q{n}a") for n in range(1, 11)}


@pytest.mark.unit
class TestParsing:
    def test_a_quiz_with_its_questions_and_options(self):
        [block] = page_quiz.parse_blocks(f"<p>Policy</p>{quiz()}")

        assert (block.id, block.kind, block.total, block.pass_mark) == ("b1", "quiz", 10, 8)
        assert block.questions[0].id == "q1"
        assert block.questions[0].options == ["q1a", "q1b", "q1c", "q1d"]

    def test_a_block_without_questions_is_an_acknowledgement(self):
        [block] = page_quiz.parse_blocks(
            '<quiz-block-component data-id="b"><p>I have read it.</p></quiz-block-component>'
        )

        assert block.kind == "acknowledgement"
        assert block.total == 0

    def test_finds_a_block_by_id(self):
        html = quiz("b1") + quiz("b2", questions=2)

        assert page_quiz.find_block(html, "b2").total == 2
        assert page_quiz.find_block(html, "b3") is None

    def test_nodes_without_ids_are_left_out(self):
        html = "<quiz-block-component><p>x</p></quiz-block-component>" + quiz(questions=1).replace('data-id="q1"', "")

        [block] = page_quiz.parse_blocks(html)
        assert block.questions == []

    @pytest.mark.parametrize(("value", "expected"), [("8", 8), ("12", 10), (None, 10), ("x", 10), ("-1", 10)])
    def test_the_pass_mark_is_at_most_the_number_of_questions(self, value, expected):
        [block] = page_quiz.parse_blocks(quiz(pass_mark=value))

        assert block.required_score == expected


@pytest.mark.unit
class TestEnsureIds:
    def test_gives_ids_to_quiz_nodes_without_one(self):
        html = page_quiz.ensure_ids(
            "<quiz-block-component><p>x</p><quiz-question-component><p>q</p>"
            "<quiz-option-component><p>a</p></quiz-option-component>"
            "<quiz-option-component><p>b</p></quiz-option-component>"
            "</quiz-question-component></quiz-block-component>"
        )

        [block] = page_quiz.parse_blocks(html)
        assert block.id and block.questions[0].id and len(block.questions[0].options) == 2
        assert len({block.id, block.questions[0].id, *block.questions[0].options}) == 4

    def test_keeps_existing_ids_and_the_body_as_it_is(self):
        html = quiz()

        assert page_quiz.ensure_ids(html) is html

    def test_a_duplicated_id_gets_a_new_one(self):
        html = page_quiz.ensure_ids(quiz("b1", questions=1) + quiz("b1", questions=1))

        assert [block.id for block in page_quiz.parse_blocks(html)][0] == "b1"
        assert len({block.id for block in page_quiz.parse_blocks(html)}) == 2

    def test_leaves_other_html_alone(self):
        assert page_quiz.ensure_ids("<p>plain</p>") == "<p>plain</p>"


@pytest.mark.unit
class TestMarking:
    def block(self):
        return page_quiz.parse_blocks(quiz())[0]

    def test_all_right(self):
        assert page_quiz.mark(self.block(), KEY, answers()) == (10, [], True)

    def test_eight_of_ten_passes(self):
        assert page_quiz.mark(self.block(), KEY, answers(wrong=2)) == (8, ["q1", "q2"], True)

    def test_seven_of_ten_fails(self):
        score, wrong, passed = page_quiz.mark(self.block(), KEY, answers(wrong=3))

        assert (score, passed) == (7, False)
        assert wrong == ["q1", "q2", "q3"]

    def test_every_question_must_be_answered(self):
        given = answers()
        del given["q4"]

        with pytest.raises(QuizError) as error:
            page_quiz.mark(self.block(), KEY, given)
        assert error.value.code == "ANSWERS_INCOMPLETE"

    @pytest.mark.parametrize(
        "change", [{"q1": "q2a"}, {"q1": "nope"}, {"q99": "q1a"}], ids=["other question", "unknown", "no question"]
    )
    def test_unknown_options_and_questions_are_refused(self, change):
        with pytest.raises(QuizError) as error:
            page_quiz.mark(self.block(), KEY, {**answers(), **change})
        assert error.value.code == "INVALID_ANSWERS"

    def test_an_incomplete_key_marks_nothing(self):
        key = SimpleNamespace(answers={"q1": "q1a"})

        with pytest.raises(QuizError) as error:
            page_quiz.mark(self.block(), key, answers())
        assert error.value.code == "KEY_INCOMPLETE"

    def test_a_key_option_that_is_no_longer_in_the_question_is_incomplete(self):
        key = SimpleNamespace(answers={**KEY.answers, "q1": "gone"})

        assert page_quiz.key_complete(self.block(), key) is False
        assert page_quiz.key_complete(self.block(), KEY) is True
