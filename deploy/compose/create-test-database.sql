-- Runs once, when docker compose creates the database volume: a second, empty database that
-- the tests use (tests/conftest.py). The tests delete everything in it between tests.
CREATE DATABASE ruilingen_test;
