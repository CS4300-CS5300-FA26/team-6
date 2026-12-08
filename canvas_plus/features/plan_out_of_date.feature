Feature: Out-of-date study plans
  As a student
  I want to be told when a study plan no longer fits my availability or due dates
  So that I don't follow a plan that schedules work when I'm busy or after it's due

  # The date and time are fixed in a past year, so code that reads the real
  # clock cannot pass by accident. At noon on Wednesday, Monday's sessions are
  # over and Thursday's haven't started. This week runs Monday, November 16 to
  # Sunday, November 22, 2020; day names below mean days in this week.
  #
  # A plan is out of date when one of its sessions that has not happened yet is
  # no longer inside my availability, or ends after its assignment is due
  # (unless that session was scheduled late on purpose). Each "I have a study
  # plan with ..." line is a separate plan.
  Background:
    Given it is Wednesday, November 18, 2020 at 12:00 PM
    And I am logged in as a student

  # Out of date

  Scenario: Removing availability under a session makes the plan out of date
    Given I am available on Thursday from 10:00 AM to 12:00 PM
    And "HW3" is due on Saturday at 11:59 PM
    And I have a study plan with a session for "HW3" on Thursday from 10:00 AM to 11:00 AM
    When I deselect the Thursday 10 AM block and save
    And I view the Study Plan page
    Then I am told my study plan is out of date because my "HW3" session on Thursday at 10:00 AM is outside my availability

  Scenario: Moving a due date before a session makes the plan out of date
    Given I am available on Friday from 2:00 PM to 4:00 PM
    And "HW3" is due on Saturday at 11:59 PM
    And I have a study plan with a session for "HW3" on Friday from 2:00 PM to 3:00 PM
    When the due date for "HW3" moves to Friday at 9:00 AM
    And I view the Study Plan page
    Then I am told my study plan is out of date because my "HW3" session on Friday at 2:00 PM ends after its due date, Friday at 9:00 AM

  # Not out of date

  Scenario: A student with no plan is not warned
    Given I have not generated a study plan
    When I view the Study Plan page
    Then I am not told that any study plan is out of date

  Scenario: A plan that still fits is not out of date
    Given I am available on Thursday from 10:00 AM to 12:00 PM
    And "HW3" is due on Saturday at 11:59 PM
    And I have a study plan with a session for "HW3" on Thursday from 10:00 AM to 11:00 AM
    When I view the Study Plan page
    Then I am not told that any study plan is out of date

  Scenario: Adding availability on another day leaves the plan up to date
    Given I am available on Thursday from 10:00 AM to 12:00 PM
    And "HW3" is due on Saturday at 11:59 PM
    And I have a study plan with a session for "HW3" on Thursday from 10:00 AM to 11:00 AM
    When I select the Friday 2 PM block and save
    And I view the Study Plan page
    Then I am not told that any study plan is out of date

  Scenario: Moving a due date later leaves the plan up to date
    Given I am available on Friday from 2:00 PM to 4:00 PM
    And "HW3" is due on Saturday at 11:59 PM
    And I have a study plan with a session for "HW3" on Friday from 2:00 PM to 3:00 PM
    When the due date for "HW3" moves to next Monday at 11:59 PM
    And I view the Study Plan page
    Then I am not told that any study plan is out of date

  # The session already happened, so changing the plan can't help.
  Scenario: A past session outside my availability does not make the plan out of date
    Given "HW3" is due on Saturday at 11:59 PM
    And I have a study plan with a session for "HW3" on Monday from 10:00 AM to 11:00 AM
    When I view the Study Plan page
    Then I am not told that any study plan is out of date

  # The student asked for this session to be after the due date.
  Scenario: A session scheduled late on purpose does not make the plan out of date
    Given I am available on Friday from 2:00 PM to 4:00 PM
    And "HW3" is due on Thursday at 11:59 PM
    And I have a study plan with a late session for "HW3" on Friday from 2:00 PM to 3:00 PM
    When I view the Study Plan page
    Then I am not told that any study plan is out of date

  # Discarding

  Scenario: Discarding removes only the plans that are out of date
    Given I am available on Thursday from 11:00 AM to 12:00 PM
    And "HW3" is due on Saturday at 11:59 PM
    And "Lab 4" is due on Saturday at 11:59 PM
    And I have a study plan with a session for "HW3" on Thursday from 10:00 AM to 11:00 AM
    And I have a study plan with a session for "Lab 4" on Thursday from 11:00 AM to 12:00 PM
    When I discard my out-of-date study plans
    Then my study plan for "HW3" is gone
    And my study plan for "Lab 4" is kept

  # Deleting is permanent, so Discard only removes what the warning listed. Here
  # Lab 4's plan goes out of date in another tab after the warning loaded.
  Scenario: Discarding only removes the plans the warning showed me
    Given I am available on Friday from 2:00 PM to 4:00 PM
    And "HW3" is due on Saturday at 11:59 PM
    And "Lab 4" is due on Saturday at 11:59 PM
    And I have a study plan with a session for "HW3" on Thursday from 10:00 AM to 11:00 AM
    And I have a study plan with a session for "Lab 4" on Friday from 2:00 PM to 3:00 PM
    When I open the Study Plan page and see the out-of-date warning
    And I deselect the Friday 2 PM block and save
    And I press Discard on the warning I saw
    Then my study plan for "HW3" is gone
    And my study plan for "Lab 4" is kept

  # Abuse cases

  # A check that looks at everyone's sessions would warn me about theirs,
  # and the reason text would show me their assignment titles. The other
  # student has no availability, so their plan really is out of date.
  Scenario: Another student's out-of-date plan is never reported to me
    Given another student has a study plan with a session for "Their Thesis" on Thursday from 10:00 AM to 11:00 AM
    When I view the Study Plan page
    Then I am not told that any study plan is out of date
    And I do not see "Their Thesis"

  # A check that reads everyone's availability would think my session is covered.
  Scenario: Another student's availability does not hide a problem with my plan
    Given "HW3" is due on Saturday at 11:59 PM
    And I have a study plan with a session for "HW3" on Thursday from 10:00 AM to 11:00 AM
    And another student is available on Thursday from 10:00 AM to 12:00 PM
    When I view the Study Plan page
    Then I am told my study plan is out of date because my "HW3" session on Thursday at 10:00 AM is outside my availability

  # A discard that forgets whose plans it is deleting would delete theirs.
  Scenario: Discarding never deletes another student's plans
    Given "HW3" is due on Saturday at 11:59 PM
    And I have a study plan with a session for "HW3" on Thursday from 10:00 AM to 11:00 AM
    And another student has a study plan with a session for "Their Thesis" on Thursday from 10:00 AM to 11:00 AM
    When I discard my out-of-date study plans
    Then my study plan for "HW3" is gone
    And the other student's study plan for "Their Thesis" is kept

  # Deleting is a change, so it must need a submitted form, not just a visit.
  # "Refused" means the address exists and rejects the visit, so a missing
  # address (which also deletes nothing) cannot pass this scenario.
  Scenario: Following a plain link to the discard address deletes nothing
    Given "HW3" is due on Saturday at 11:59 PM
    And I have a study plan with a session for "HW3" on Thursday from 10:00 AM to 11:00 AM
    When I follow a plain link to discard my out-of-date study plans
    Then the visit is refused
    And my study plan for "HW3" is kept
