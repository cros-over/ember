#include "src/ember/ember_launch.h"

int main(int argc, char** argv) {
  return argc == 3 && ash::SendEmberLaunch(argv[1], argv[2]) ? 0 : 1;
}
