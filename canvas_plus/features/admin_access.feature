Feature: Restricted administrative access
  Administrative endpoints must only be accessible
  from authorized networks.

  Scenario: Unauthorized IP cannot access the admin dashboard
    Given the administrative allowlist contains "192.0.2.10"
    When a client from "198.51.100.20" requests the admin dashboard
    Then the administrative response status is 404

  Scenario: Authorized IP can access the admin login
    Given the administrative allowlist contains "192.0.2.10"
    When a client from "192.0.2.10" requests the admin login
    Then the administrative response status is 200

  Scenario: Unauthorized IP cannot access the admin login
    Given the administrative allowlist contains "192.0.2.10"
    When a client from "198.51.100.20" requests the admin login
    Then the administrative response status is 404

  Scenario: Empty allowlist disables administrative access
    Given the administrative allowlist is empty
    When a client from "192.0.2.10" requests the admin login
    Then the administrative response status is 404

  Scenario: Administrative restrictions do not affect student login
    Given the administrative allowlist is empty
    When a client from "198.51.100.20" requests the student login
    Then the administrative response status is 200

  Scenario: Spoofed forwarded headers cannot bypass direct access restrictions
    Given the administrative allowlist contains "192.0.2.10"
    When a client from "198.51.100.20" requests the admin login claiming "192.0.2.10"
    Then the administrative response status is 404