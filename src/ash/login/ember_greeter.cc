#include "ash/login/ember_greeter.h"

#include <fcntl.h>
#include <sys/socket.h>

#include <array>
#include <optional>
#include <utility>

#include "base/check.h"
#include "base/command_line.h"
#include "base/functional/bind.h"
#include "base/json/json_reader.h"
#include "base/json/json_writer.h"
#include "base/logging.h"
#include "base/posix/eintr_wrapper.h"
#include "base/process/process.h"
#include "base/strings/string_number_conversions.h"
#include "base/strings/utf_string_conversions.h"

namespace ash {

namespace {

constexpr char kSwitch[] = "ember-greeter-fd";

int GreeterDescriptor() {
  int fd = -1;
  CHECK(base::StringToInt(
      base::CommandLine::ForCurrentProcess()->GetSwitchValueASCII(kSwitch),
      &fd));
  PCHECK(fcntl(fd, F_SETFD, FD_CLOEXEC) == 0);
  return fd;
}

}  // namespace

// static
EmberGreeter* EmberGreeter::Get() {
  static const bool enabled =
      base::CommandLine::ForCurrentProcess()->HasSwitch(kSwitch);
  if (!enabled) {
    return nullptr;
  }
  static base::NoDestructor<EmberGreeter> greeter(GreeterDescriptor());
  return greeter.get();
}

EmberGreeter::EmberGreeter(int fd)
    : fd_(fd),
      watcher_(base::FileDescriptorWatcher::WatchReadable(
          fd,
          base::BindRepeating(&EmberGreeter::OnReadable,
                              base::Unretained(this)))) {}

EmberGreeter::~EmberGreeter() = default;

void EmberGreeter::NotifyReady() {
  Send("ready");
}

void EmberGreeter::Authenticate(const std::string& email,
                                const std::string& password,
                                base::OnceClosure on_failure) {
  message_.clear();
  on_failure_ = std::move(on_failure);
  Send("login",
       base::DictValue().Set("user", email).Set("password", password));
}

void EmberGreeter::ShutDown() {
  Send("shutdown");
}

void EmberGreeter::Send(std::string_view action, base::DictValue request) {
  request.Set("action", action);
  const std::string data = base::WriteJson(request).value_or(std::string());
  if (HANDLE_EINTR(send(fd_, data.data(), data.size(), MSG_NOSIGNAL)) < 0) {
    PLOG(ERROR) << "The login helper is unavailable";
    base::Process::TerminateCurrentProcessImmediately(1);
  }
}

void EmberGreeter::OnReadable() {
  std::array<char, 4096> buffer;
  const ssize_t size =
      HANDLE_EINTR(recv(fd_, buffer.data(), buffer.size(), MSG_DONTWAIT));
  if (size < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
    return;
  }
  if (size <= 0) {
    LOG(ERROR) << "The login helper stopped";
    base::Process::TerminateCurrentProcessImmediately(1);
  }
  const std::optional<base::DictValue> reply = base::JSONReader::ReadDict(
      std::string_view(buffer.data(), static_cast<size_t>(size)),
      base::JSON_PARSE_RFC);
  if (reply) {
    if (const std::string* message = reply->FindString("message")) {
      message_ = base::UTF8ToUTF16(*message);
    }
  }
  if (on_failure_) {
    std::move(on_failure_).Run();
  }
}

}  // namespace ash
