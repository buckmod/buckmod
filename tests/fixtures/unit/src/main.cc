#include <cstdio>
#include <cstring>

extern "C" const char *case_name();
extern "C" int run_case();

int main(int argc, char **argv) {
  if (argc == 2 && std::strcmp(argv[1], "--list") == 0) {
    std::puts(case_name());
    return 0;
  }
  return run_case();
}
