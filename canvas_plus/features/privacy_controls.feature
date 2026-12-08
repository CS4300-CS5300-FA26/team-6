Feature: Manage my credentials and personal data
  As a student
  I want to change my password, disconnect Canvas, and delete my account
  So that I can revoke access and remove my personal data when I stop using Canvas+

  Scenario: Student changes their password
    Given I am a signed-in student with a saved Canvas connection
    When I change my password from the settings page
    Then I see "Your password was changed. Other devices were signed out."
    And I can sign in with my new password

  Scenario: Student disconnects Canvas after confirming
    Given I am a signed-in student with a saved Canvas connection
    When I open "Disconnect Canvas" from the settings page
    Then I see "Disconnect Canvas?"
    And my Canvas connection is still saved
    When I confirm disconnecting Canvas
    Then I see "Canvas disconnected. Your saved token was deleted."
    And my Canvas connection and encrypted token are gone
    When I open the courses page
    Then I see "Connect Canvas to see your courses."

  Scenario: Student deletes their account after confirming
    Given I am a signed-in student with a saved Canvas connection
    And I have uploaded a study file
    When I confirm deleting my account with my password
    Then I see "Your account and stored files were deleted."
    And my account, Canvas connection, and uploaded file are gone

  Scenario: Wrong password keeps the account
    Given I am a signed-in student with a saved Canvas connection
    And I have uploaded a study file
    When I try to delete my account with the wrong password
    Then I see "Your current password was incorrect"
    And my account, Canvas connection, and uploaded file are still saved
