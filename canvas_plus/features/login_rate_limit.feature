Feature: Login rate limiting

  Scenario: A login limit applies across surfaces and expires
    Given an administrator account exists for the rate-limit journey
    And five failed sign-in attempts reach the student login limit
    When invalid and valid credentials are submitted to the admin login during cool-off
    Then both blocked responses show the generic login message
    And neither blocked attempt creates an authenticated session
    When the 15-minute cool-off has passed
    And valid credentials are submitted to the admin login
    Then the administrator signs in successfully