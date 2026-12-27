#pragma once
#define MTEST_CASE(name)                                                       \
  extern "C" const char *case_name() { return name; }                           \
  extern "C" int run_case()
#define MTEST_CHECK_EQ(a, b) return (a) != (b)
