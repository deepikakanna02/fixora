import re

class LogProcessor:
    # Patterns to strip
    TIMESTAMP_PATTERNS = [
        re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+Z\s*', re.MULTILINE), # ISO
        re.compile(r'^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\]\s*', re.MULTILINE), # Jenkins
        re.compile(r'^\d{10}\s+', re.MULTILINE) # Unix
    ]
    ANSI_ESCAPE = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')
    CONSOLE_NOISE = [
        re.compile(r'^Started by.*$', re.MULTILINE),
        re.compile(r'^Building in workspace.*$', re.MULTILINE),
        re.compile(r'^\[Pipeline\].*$', re.MULTILINE)
    ]
    
    def clean(self, raw_log: str) -> str:
        text = self.ANSI_ESCAPE.sub('', raw_log)
        for pattern in self.TIMESTAMP_PATTERNS:
            text = pattern.sub('', text)
        for pattern in self.CONSOLE_NOISE:
            text = pattern.sub('', text)
        # Collapse multiple blank lines
        text = re.sub(r'\n{3,}', '\n\n', text)
        return text.strip()
    
    def extract_key_lines(self, log: str) -> str:
        keywords = ['ERROR', 'FATAL', 'Exception', 'FAILED', 'error:', 'failed:', 'OOMKilled', 'Cannot', 'No such file', 'Connection refused', 'timeout']
        lines = log.split('\n')
        extracted = []
        for i, line in enumerate(lines):
            if any(k.lower() in line.lower() for k in keywords):
                start = max(0, i - 2)
                end = min(len(lines), i + 3)
                extracted.extend(lines[start:end])
                extracted.append("---")
        
        # Remove duplicates while preserving order
        seen = set()
        result = []
        for item in extracted:
            if item not in seen or item == "---":
                seen.add(item)
                result.append(item)
        return '\n'.join(result)
    
    def truncate_to_tokens(self, text: str, max_tokens: int = 4000) -> str:
        # Rough token count: len(text) // 4
        estimated_tokens = len(text) // 4
        if estimated_tokens <= max_tokens:
            return text
        
        # If over limit: keep first 20% + last 80% (tail is more useful)
        max_chars = max_tokens * 4
        head_chars = int(max_chars * 0.2)
        tail_chars = int(max_chars * 0.8)
        
        return (
            text[:head_chars] + 
            "\n\n...[TRUNCATED FOR LENGTH]...\n\n" + 
            text[-tail_chars:]
        )
    
    def process(self, raw_log: str, max_tokens: int = 4000) -> str:
        cleaned = self.clean(raw_log)
        key_lines = self.extract_key_lines(cleaned)
        
        # If key_lines are sufficient (more than just a few lines), use them
        if len(key_lines.split('\n')) > 10:
            final_text = key_lines
        else:
            final_text = cleaned
            
        return self.truncate_to_tokens(final_text, max_tokens)
