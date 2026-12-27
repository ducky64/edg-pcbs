#pragma once

// Touchless tap / hold-to-dim gestures from a distance sensor, used by iotknob_led.yml.
// Has no ESPHome dependencies so it can be tested on a computer.

#include <algorithm>
#include <cstdint>
#include <limits>
#include <optional>

class HandGesture {
 public:
  enum class Action {
    NONE,
    TAP,  // hand triggered, then left within tap_window_ms
    DIM,  // hand held, value is the brightness to set, which moves toward the hand position, from 0 (min_distance
          // or closer) to 1 (max_distance)
  };

  enum class State {
    IDLE,          // nothing nearby
    NEAR,          // idle or inhibited, but something is nearby
    TRIGGER_WAIT,  // hand within trigger_distance, but not yet for trigger_ms
    TAP_WINDOW,    // hand triggered, is a tap if it leaves now
    DIMMING,       // hand held past tap_window_ms
  };

  struct Result {
    Action action;
    float value;  // only for DIM
    float target;  // only for DIM, the brightness at the hand position, which value moves toward
    State state;
  };

  // Tuning, distances in meters
  float trigger_distance = 0.15f;  // hand must be this close to start a gesture, but can then move up to max_distance
  float invalid_distance = 0.02f;  // this or below this is considered off-scale high, likely from enclosure reflections
  float min_distance = 0.10f;  // ranging for zero brightness
  float max_distance = 0.20f;  // ranging for full brightness
  float near_distance = 0.25f;  // for faster ranging, also upper limit to stay in dimming
  uint32_t trigger_ms = 250;  // time the hand must stay within trigger_distance to start a gesture
  uint32_t tap_window_ms = 750;  // after triggering, leaving within this is a tap, staying longer is dimming
  float slew_s = 2.0f;  // seconds to dim from full off to full on, or back
  uint32_t inhibit_ms = 1000;
  uint32_t idle_interval_ms = 250;   // 4 Hz
  uint32_t active_interval_ms = 50;  // 20 Hz

  // Call when the knob is used, since the hand turning it is also seen by the sensor.
  // Gestures are ignored until the hand has been gone for inhibit_ms.
  void inhibit(uint32_t now) {
    this->inhibit_end_ = now + this->inhibit_ms;
    this->clear_();
  }

  // Call regularly with each reading, zero or NAN if nothing is detected, and the current brightness, 0 if off.
  Result update(uint32_t now, float distance, float brightness) {
    // capped so a delayed reading doesn't allow a jump
    const uint32_t dt = std::min(now - this->last_update_, 2 * this->active_interval_ms);
    this->last_update_ = now;

    if (!(distance > this->invalid_distance)) {  // also true for NAN
      distance = std::numeric_limits<float>::infinity();
    }

    // default result is for no gesture in progress
    Result result{Action::NONE, 0, 0, distance <= this->near_distance ? State::NEAR : State::IDLE};

    if (static_cast<int32_t>(this->inhibit_end_ - now) > 0) {
      if (distance <= this->max_distance) {  // latch inhibit if active
        this->inhibit_end_ = now + this->inhibit_ms;
      }
      this->clear_();
      return result;
    }
    this->inhibit_end_ = now;  // update to prevent inhibit_end from wrapping

    if (!this->trigger_start_.has_value()) {  // idle
      if (distance <= this->trigger_distance) {
        this->trigger_start_ = now;
        result.state = State::TRIGGER_WAIT;
      }
    } else if (!this->active_start_.has_value()) {  // trigger wait
      if (distance > this->trigger_distance) {
        this->clear_();
      } else if (now - *this->trigger_start_ < this->trigger_ms) {
        result.state = State::TRIGGER_WAIT;
      } else {
        this->active_start_ = now;
        result.state = State::TAP_WINDOW;
      }
    } else if (now - *this->active_start_ < this->tap_window_ms) {  // tap window
      if (distance > this->trigger_distance) {
        this->clear_();
        result.action = Action::TAP;
      } else {
        result.state = State::TAP_WINDOW;
      }
    } else {  // dimming
      if (distance > this->near_distance) {
        this->clear_();
      } else {
        const float position =
            std::clamp((distance - this->min_distance) / (this->max_distance - this->min_distance), 0.0f, 1.0f);
        const float max_delta = dt / (this->slew_s * 1000);
        result.action = Action::DIM;
        result.target = position;
        result.value = brightness + std::clamp(position - brightness, -max_delta, max_delta);
        result.state = State::DIMMING;
      }
    }
    return result;
  }

  // How long after the start of this reading to start the next one, faster when something is nearby.
  uint32_t get_interval(State state) const {
    return state == State::IDLE ? this->idle_interval_ms : this->active_interval_ms;
  }

 protected:
  void clear_() {
    this->trigger_start_.reset();
    this->active_start_.reset();
  }

  uint32_t last_update_{0};                // for the slew rate limit
  uint32_t inhibit_end_{0};                // gestures are ignored before this
  std::optional<uint32_t> trigger_start_;  // when the hand came within trigger_distance, empty if not
  std::optional<uint32_t> active_start_;   // when the gesture triggered, empty if not
};

// Index of the last lit pixel when showing a brightness as a bar. The first pixel is lit at any brightness.
inline int bar_pixel(float brightness, int num_pixels) {
  return std::clamp(static_cast<int>(brightness * num_pixels - 0.5f), 0, num_pixels - 1);
}

// Defined here since ESPHome globals are declared before includes, so can't use this type
inline HandGesture hand_gesture;
inline HandGesture::State hand_state = HandGesture::State::IDLE;  // from the last reading, for user feedback
inline std::optional<float> hand_target;  // brightness at the hand position, empty if not dimming
