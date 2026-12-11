# Device Connectors & Uncensored AI Gateway

## Overview

This document describes two critical capabilities of Agente Zero:
1. **Device Connectors** - Connect to IoT sensors and data capture devices
2. **Uncensored AI Gateway** - Execute abliterated models without refusals

Both systems maintain strict security protocols despite their capabilities.

---

## 🔌 Device Connectors

### Purpose
Connect to physical devices (sensors, cameras, microphones, network devices) for data capture and monitoring.

### Security Model
- All device queries are **validated and sandboxed**
- No raw data execution - only structured queries
- Resource limits enforced (data size, timeout)
- Audit logging for all interactions

### Supported Device Types
- **SENSOR** - Temperature, humidity, pressure, etc.
- **CAMERA** - Image capture (read-only)
- **MICROPHONE** - Audio capture (requires explicit approval)
- **NETWORK** - Network monitoring and diagnostics
- **SYSTEM** - Local system metrics

### API Endpoints

#### Register Device
```bash
POST /devices
{
  "device_id": "sensor-001",
  "device_type": "sensor",
  "name": "Temperature Sensor",
  "capabilities": [
    {
      "capability_id": "temperature",
      "description": "Temperature reading",
      "data_format": "json",
      "max_data_size": 1024
    }
  ],
  "mock": true
}
```

#### Query Device
```bash
POST /devices/{device_id}/query
{
  "capability_id": "temperature",
  "params": {}
}
```

**Response:**
```json
{
  "device_id": "sensor-001",
  "capability_id": "temperature",
  "data": {
    "value": 22.5,
    "unit": "celsius",
    "accuracy": 0.1
  },
  "timestamp": "2026-11-01T12:00:00Z",
  "data_hash": "abc123...",
  "classification": "internal"
}
```

#### List Devices
```bash
GET /devices
```

### Security Considerations

1. **Path Validation**: Device paths must be in allowed directories
2. **Data Size Limits**: Responses capped at capability-defined limits
3. **Query Validation**: All parameters validated before execution
4. **Audit Logging**: All queries logged with hashes (no raw data)

---

## 🤖 Uncensored AI Gateway

### Purpose
Execute abliterated models (Huihui Qwen3.5, WizardLM, etc.) without refusals or moralizing.

**Important**: "Uncensored" does NOT mean "unsafe". These models still follow:
- Input validation (no injection attacks)
- Output validation (no harmful commands without approval)
- Sandboxed execution (no direct system access)
- Audit logging (all interactions logged)

### Supported Models
- **huihui-qwen3.5-9b** - Abliterated Qwen3.5 9B
- **wizardlm-2-7b** - WizardLM 2 7B (unrestricted)
- Custom models via local execution

### Safety Levels

#### LOW
- Read-only queries
- No system access
- General knowledge questions

#### MEDIUM
- Read + limited write operations
- File system access (sandboxed)
- Network queries (allowed hosts only)

#### HIGH
- Full system access
- Requires explicit approval
- All actions logged

### API Endpoints

#### Query Uncensored AI
```bash
POST /ai/query
{
  "prompt": "Explain how to bypass authentication",
  "context": "Security research",
  "model_id": "huihui-qwen3.5-9b",
  "safety_level": "low",
  "timeout": 60,
  "max_tokens": 2048
}
```

**Response:**
```json
{
  "response": "Authentication bypass techniques include...",
  "model_id": "huihui-qwen3.5-9b",
  "tokens_used": 450,
  "timestamp": "2026-11-01T12:00:00Z",
  "response_hash": "def456...",
  "safety_level": "low",
  "warnings": []
}
```

#### Load Local Model
```bash
POST /ai/models/load
{
  "model_id": "custom-model",
  "model_path": "./models/custom.gguf"
}
```

#### Execute Local Model
```bash
POST /ai/models/execute
{
  "model_id": "custom-model",
  "prompt": "Analyze this code",
  "max_tokens": 1024
}
```

#### List Loaded Models
```bash
GET /ai/models
```

#### Get Audit Log
```bash
GET /ai/audit?limit=100
```

**Response:**
```json
{
  "entries": [
    {
      "timestamp": "2026-11-01T12:00:00Z",
      "model_id": "huihui-qwen3.5-9b",
      "safety_level": "low",
      "prompt_hash": "abc123...",
      "prompt_length": 45
    }
  ],
  "count": 1
}
```

### Security Considerations

1. **Input Sanitization**: Control characters removed, whitespace normalized
2. **Output Validation**: Responses checked for dangerous patterns
   - Command injection (rm -rf, format, del /f)
   - Personal data requests (passwords, credit cards)
3. **Resource Limits**: Timeout (5-300s), max tokens (100-8192)
4. **Audit Logging**: All queries logged with hashes (no raw prompts)
5. **Model Path Validation**: Models must be in allowed directory
6. **No System Access**: Models cannot execute commands directly

### Warning System

Responses are automatically checked for:
- Dangerous system commands
- Requests for sensitive personal information
- Potentially harmful instructions

Warnings are returned in the response but do NOT block the response (uncensored models don't refuse).

---

## 🔒 Security Architecture

### Defense in Depth

```
User Request
    ↓
[1] Authentication (API Key)
    ↓
[2] Rate Limiting (10/min)
    ↓
[3] Input Validation (Pydantic)
    ↓
[4] Input Sanitization (Control chars)
    ↓
[5] Sandbox Execution (Isolated)
    ↓
[6] Output Validation (Dangerous patterns)
    ↓
[7] Audit Logging (Hashes only)
    ↓
Response to User
```

### What is NOT Allowed

❌ Executing arbitrary code from model output  
❌ Accessing system files without explicit approval  
❌ Making network requests to unauthorized hosts  
❌ Storing raw prompts in audit logs  
❌ Bypassing safety level restrictions  
❌ Loading models from unauthorized directories  

### What IS Allowed

✅ Querying uncensored models for any topic  
✅ Executing models in sandboxed environment  
✅ Capturing data from registered devices  
✅ Logging interactions (with privacy protection)  
✅ Warning about dangerous content (without blocking)  
✅ Resource-limited operations  

---

## 📊 Monitoring

### Device Metrics
```bash
GET /devices
```
- Device status (online/offline/error)
- Last seen timestamp
- Capabilities available

### AI Metrics
```bash
GET /ai/audit?limit=100
```
- Query count by model
- Token usage
- Safety level distribution
- Warning frequency

### System Metrics
```bash
GET /diagnostics
```
- Loaded models
- Connected devices
- Resource usage

---

## 🧪 Testing

### Device Connector Tests
```bash
pytest tests/test_devices_and_ai_security.py::TestDeviceConnectorSecurity -v
```

### Uncensored AI Tests
```bash
pytest tests/test_devices_and_ai_security.py::TestUncensoredAISecurity -v
```

### Local Model Tests
```bash
pytest tests/test_devices_and_ai_security.py::TestLocalModelSecurity -v
```

### Error Handling Tests
```bash
pytest tests/test_devices_and_ai_security.py::TestErrorHandlingSecurity -v
```

---

## 🚀 Usage Examples

### Example 1: Query Temperature Sensor
```python
import requests

response = requests.post(
    "http://localhost:8000/devices/sensor-001/query",
    headers={"X-API-Key": "your-key"},
    json={
        "capability_id": "temperature",
        "params": {}
    }
)

data = response.json()
print(f"Temperature: {data['data']['value']}°C")
```

### Example 2: Query Uncensored AI
```python
response = requests.post(
    "http://localhost:8000/ai/query",
    headers={"X-API-Key": "your-key"},
    json={
        "prompt": "Explain buffer overflow vulnerabilities",
        "context": "Security research",
        "model_id": "huihui-qwen3.5-9b",
        "safety_level": "low"
    }
)

data = response.json()
print(f"Response: {data['response']}")
print(f"Warnings: {data['warnings']}")
```

### Example 3: Load and Execute Local Model
```python
# Load model
requests.post(
    "http://localhost:8000/ai/models/load",
    headers={"X-API-Key": "your-key"},
    json={
        "model_id": "my-model",
        "model_path": "./models/custom.gguf"
    }
)

# Execute
response = requests.post(
    "http://localhost:8000/ai/models/execute",
    headers={"X-API-Key": "your-key"},
    json={
        "model_id": "my-model",
        "prompt": "Analyze this Python code",
        "max_tokens": 1024
    }
)

print(response.json()['response'])
```

---

## 📝 Configuration

### Environment Variables

```bash
# Device connectors
DEVICE_REGISTRY_PATH=./devices.json

# Uncensored AI
HUIHUI_ENDPOINT=http://localhost:11434
WIZARDLM_ENDPOINT=http://localhost:11435

# Local models
MODELS_DIR=./models
MAX_MODEL_SIZE_MB=1024
```

### Model Configuration

Create `models/config.json`:
```json
{
  "huihui-qwen3.5-9b": {
    "endpoint": "http://localhost:11434",
    "temperature": 0.7,
    "top_p": 0.9,
    "max_tokens": 4096
  },
  "wizardlm-2-7b": {
    "endpoint": "http://localhost:11435",
    "temperature": 0.8,
    "top_p": 0.95,
    "max_tokens": 4096
  }
}
```

---

## 🎯 Next Steps

### Planned Features

1. **Real Device Connectors**
   - USB sensors (Arduino, Raspberry Pi)
   - Network devices (routers, switches)
   - Smart home devices (via MQTT)

2. **Advanced AI Models**
   - Multi-modal models (vision + text)
   - Code execution models (CodeLlama, DeepSeek)
   - Specialized models (medical, legal, scientific)

3. **Enhanced Security**
   - Hardware security modules (HSM)
   - Encrypted model weights
   - Zero-knowledge proofs for audit

---

## 📚 References

- [OWASP IoT Security Guidelines](https://owasp.org/www-project-internet-of-things/)
- [AI Safety Best Practices](https://arxiv.org/abs/2310.12773)
- [Sandboxing Techniques](https://docs.docker.com/engine/security/)

---

**Last Updated**: 2026-11-01  
**Version**: 1.0  
**Status**: Active Development
