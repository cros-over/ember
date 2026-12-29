#ifndef CHROME_BROWSER_ASH_REMOTE_APPS_EMBER_LAUNCH_H_
#define CHROME_BROWSER_ASH_REMOTE_APPS_EMBER_LAUNCH_H_

#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include <algorithm>
#include <string_view>

namespace ash {

inline bool SendEmberLaunch(std::string_view path, std::string_view key) {
  sockaddr_un address{};
  if (path.empty() || path.size() >= sizeof(address.sun_path) || key.empty() ||
      key.size() > 3 || key.find_first_not_of("0123456789") != key.npos) {
    return false;
  }
  address.sun_family = AF_UNIX;
  std::ranges::copy(path, address.sun_path);
  int fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
  if (fd < 0) {
    return false;
  }
  ssize_t sent = sendto(fd, key.data(), key.size(), MSG_NOSIGNAL,
                        reinterpret_cast<const sockaddr*>(&address),
                        sizeof(address));
  close(fd);
  return sent == static_cast<ssize_t>(key.size());
}

}  // namespace ash

#endif
