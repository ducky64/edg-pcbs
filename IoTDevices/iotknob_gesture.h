#pragma once

// Touchless tap / hold-to-dim gestures from a distance sensor, used by iotknob_led.yml.
// Has no ESPHome dependencies so it can be tested on a computer.

#include <algorithm>
#include <cstdint>
#include <optional>

class HandGesture {
 public:
  enum class Action {
    NONE,
    TAP,  // hand left before hold_ms
    DIM,  // hand held, value is the brightness to set, which moves toward the hand position in the gesture range,
          // from 0 (min_distance) to 1 (max_distance)
    CANCEL,  // hand moved from the gesture range to closer than min_distance, sent once
  };

  enum class State {
    IDLE,      // nothing nearby
    NEAR,      // something nearby, but outside the gesture range or gestures are inhibited
    TAP_WAIT,  // hand in range, is a tap if it leaves now
    DIMMING,   // hand held in range
  };

  struct Result {
    Action action;
    float value;  // only for DIM
    State state;
  };

  // Tuning, distances in meters
  float off_scale_max_distance = 0.02f;  // off-scale-high range reading
  float min_distance = 0.05f;  // closer is likely a hand on the knob
  float max_distance = 0.15f;  // must be less than the distance to any fixed object
  float near_distance = 0.30f;  // only for the NEAR state
  uint32_t hold_ms = 600;
  float slew_s = 2.0f;  // seconds to dim from full off to full on, or back
  uint32_t inhibit_ms = 1000;
  uint32_t idle_interval_ms = 200;   // 5 Hz
  uint32_t active_interval_ms = 50;  // 20 Hz

  // Call when the knob is used, since the hand turning it is also seen by the sensor.
  // Gestures are ignored until the hand has been gone for inhibit_ms.
  void inhibit(uint32_t now) {
    this->inhibit_end_ = now + this->inhibit_ms;
    this->clear_();
  }

  // Call regularly with each reading, NAN if nothing is detected, and the current brightness, 0 if off.
  Result update(uint32_t now, float distance, float brightness) {
    // capped so a delayed reading doesn't allow a jump
    const uint32_t dt = std::min(now - this->last_update_, 2 * this->active_interval_ms);
    this->last_update_ = now;

    const bool detected = distance > this->off_scale_max_distance;  // false for NAN
    const State away_state = (detected && distance <= this->near_distance) ? State::NEAR : State::IDLE;

    if (static_cast<int32_t>(this->inhibit_end_ - now) > 0) {
      if (detected && distance <= this->max_distance) {  // latch inhibit if active
        this->inhibit_end_ = now + this->inhibit_ms;
      }
      return {Action::NONE, 0, away_state};
    }
    this->inhibit_end_ = now;  // update to prevent inhibit_end from wrapping

    if (distance >= this->min_distance && distance <= this->max_distance) {
      if (!this->enter_start_.has_value()) {
        this->enter_start_ = now;
      }
      if (now - *this->enter_start_ < this->hold_ms) {
        return {Action::NONE, 0, State::TAP_WAIT};
      }
      const float position = (distance - this->min_distance) / (this->max_distance - this->min_distance);
      const float max_delta = dt / (this->slew_s * 1000);
      const float delta = std::clamp(position - brightness, -max_delta, max_delta);
      return {Action::DIM, brightness + delta, State::DIMMING};
    } else {
      Action action = Action::NONE;
      if (this->enter_start_.has_value()) {  // was in range until this reading
        if (detected && distance < this->min_distance) {
          action = Action::CANCEL;
        } else if (now - *this->enter_start_ < this->hold_ms) {
          action = Action::TAP;
        }
      }
      this->clear_();
      return {action, 0, away_state};
    }
  }

  // How long after the start of this reading to start the next one, faster when something is nearby.
  uint32_t get_interval(State state) const {
    return state == State::IDLE ? this->idle_interval_ms : this->active_interval_ms;
  }

 protected:
  void clear_() { this->enter_start_.reset(); }

  uint32_t last_update_{0};              // for the slew rate limit
  uint32_t inhibit_end_{0};              // gestures are ignored before this
  std::optional<uint32_t> enter_start_;  // when the hand came in range, empty if not in range
};

// Defined here since ESPHome globals are declared before includes, so can't use this type
inline HandGesture hand_gesture;
inline HandGesture::State hand_state = HandGesture::State::IDLE;  // from the last reading, for user feedback
