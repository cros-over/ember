#ifndef ASH_SYSTEM_UNIFIED_EMBER_CONTROLS_H_
#define ASH_SYSTEM_UNIFIED_EMBER_CONTROLS_H_

#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include <algorithm>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <utility>

#include "ash/ash_export.h"
#include "base/command_line.h"
#include "base/files/file_path.h"
#include "base/files/file_util.h"
#include "base/json/json_reader.h"
#include "base/functional/bind.h"
#include "base/task/single_thread_task_runner.h"
#include "base/time/time.h"
#include "base/values.h"
#include "ui/views/view.h"
#include "ui/views/view_tracker.h"
#include "ui/views/widget/widget.h"

namespace ash {

inline base::FilePath EmberDirectory() {
  return base::CommandLine::ForCurrentProcess()->GetSwitchValuePath(
      "ember-controls");
}

// When a slider was last dragged. The published status lags behind the drag.
ASH_EXPORT inline base::TimeTicks g_ember_slider_time;

// Sends a datagram to one of the helper's sockets.
inline void EmberSendTo(std::string_view channel, std::string_view command) {
  const auto path = EmberDirectory().AppendASCII(channel);
  sockaddr_un address{};
  if (!path.IsAbsolute() || path.value().size() >= sizeof(address.sun_path)) {
    return;
  }
  address.sun_family = AF_UNIX;
  std::ranges::copy(path.value(), address.sun_path);
  int fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
  if (fd >= 0) {
    sendto(fd, command.data(), command.size(), MSG_NOSIGNAL,
           reinterpret_cast<const sockaddr*>(&address), sizeof(address));
    close(fd);
  }
}

inline void EmberSend(std::string_view command) {
  if (command.find(':') != std::string_view::npos) {
    g_ember_slider_time = base::TimeTicks::Now();
  }
  EmberSendTo("control", command);
}

// Closes the bubble containing `view` so that a new window can take focus.
inline void CloseEmberBubble(views::View* view) {
  base::SingleThreadTaskRunner::GetCurrentDefault()->PostTask(
      FROM_HERE, base::BindOnce(
                     [](std::unique_ptr<views::ViewTracker> tracker) {
                       if (tracker->view() && tracker->view()->GetWidget()) {
                         tracker->view()->GetWidget()->CloseNow();
                       }
                     },
                     std::make_unique<views::ViewTracker>(view)));
}

// Sends a command that opens a window.
inline void EmberOpen(views::View* view, const std::string& command) {
  EmberSend(command);
  CloseEmberBubble(view);
}

// Blocks on file access.
inline std::optional<base::DictValue> ReadEmberFile(
    const base::FilePath& directory,
    std::string_view name) {
  std::string data;
  base::ReadFileToStringWithMaxSize(directory.AppendASCII(name), &data,
                                    256 * 1024);
  return base::JSONReader::ReadDict(data, base::JSON_PARSE_RFC);
}

inline std::optional<base::DictValue> ReadEmberStatus(
    const base::FilePath& directory) {
  return ReadEmberFile(directory, "status");
}

}  // namespace ash

#endif
