#ifndef ASH_LOGIN_EMBER_GREETER_H_
#define ASH_LOGIN_EMBER_GREETER_H_

#include <memory>
#include <string>
#include <string_view>

#include "ash/ash_export.h"
#include "base/files/file_descriptor_watcher_posix.h"
#include "base/functional/callback.h"
#include "base/no_destructor.h"
#include "base/values.h"

namespace ash {

// Connects the login screen to ember-greeter, which asks LightDM to check
// passwords. Ember-greeter starts the session and stops Ash after a correct
// password, so Ash itself only ever learns about failures.
class ASH_EXPORT EmberGreeter {
 public:
  EmberGreeter(const EmberGreeter&) = delete;
  EmberGreeter& operator=(const EmberGreeter&) = delete;

  // Returns null unless Ash runs as the login screen.
  static EmberGreeter* Get();

  void NotifyReady();
  void Authenticate(const std::string& email,
                    const std::string& password,
                    base::OnceClosure on_failure);
  void ShutDown();

  // LightDM's explanation of the last failure, if it gave one.
  const std::u16string& message() const { return message_; }

 private:
  friend class base::NoDestructor<EmberGreeter>;

  explicit EmberGreeter(int fd);
  ~EmberGreeter();

  void Send(std::string_view action, base::DictValue request = {});
  void OnReadable();

  const int fd_;
  std::unique_ptr<base::FileDescriptorWatcher::Controller> watcher_;
  base::OnceClosure on_failure_;
  std::u16string message_;
};

}  // namespace ash

#endif  // ASH_LOGIN_EMBER_GREETER_H_
