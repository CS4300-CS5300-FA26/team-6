Feature: Adjust my assignments
  As a student, I want to adjust any assignment in the sandbox,
  so that it matches what I expect to happen in my class.

  Background:
    Given my course has graded and ungraded assignments
    And I have opened the grade sandbox

  Scenario Outline: Lock and unlock
    Given <assignment>
    When I <action>
    Then <result>

    Examples:
      | assignment                     | action                  | result                                             |
      | a locked graded assignment     | try to move it          | I'm told to unlock it first                        |
      | a locked graded assignment     | unlock it               | the sandbox grade doesn't change until I move it   |
      | an assignment I changed        | lock it                 | it keeps my score                                  |

  Scenario: Real extra credit stays reachable
    Given Canvas gave me 12 out of 10 on an assignment
    When I unlock it and lower its score
    Then I can raise it back to 12
    And its max of 10 is marked on the slider

  Scenario Outline: Turn off assignments
    When I turn off <which>
    Then the sandbox grade shows <result>

    Examples:
      | which             | result                   |
      | one assignment    | a grade that ignores it  |
      | every assignment  | a dash                   |

  Scenario Outline: Type exact numbers
    When I <action>
    Then <result>

    Examples:
      | action                                     | result                                           |
      | lower an assignment's max below its score  | its score drops to the new max                   |
      | type an exact score for an assignment      | its slider and the sandbox grade use that score  |

  Scenario Outline: Made-up assignments
    When I <action>
    Then <result>

    Examples:
      | action                                        | result                                                          |
      | add a made-up final worth 100 points          | it starts at full marks and counts toward my grade              |
      | add a 5-point extra credit assignment         | its category gains 5 points without raising the total possible  |
      | delete a made-up assignment                   | it's gone and the sandbox grade ignores it                      |
      | try to add a 26th made-up assignment          | I'm told the limit is 25                                        |

  Scenario Outline: Reset
    Given I changed several assignments
    When I reset <what>
    Then <what> is back to what Canvas has

    Examples:
      | what            |
      | one assignment  |
      | the sandbox     |
