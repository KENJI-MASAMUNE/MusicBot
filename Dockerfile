# Use the official Python image with FFmpeg preinstalled
FROM python:3.14-slim

# Install FFmpeg
# RUN apt-get update && apt-get install -y ffmpeg && rm -rf /var/lib/apt/lists/*

# Install build tools and ffmpeg
RUN apt-get update && apt-get install -y build-essential libffi-dev ffmpeg && rm -rf /var/lib/apt/lists/*

# Set working directory
WORKDIR /app

# Copy requirements and install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy bot code
COPY . .

# Start command
CMD ["python", "main.py"]