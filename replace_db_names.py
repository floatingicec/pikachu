import os
import re

directories = ['src', 'scripts']
for d in directories:
    for root, dirs, files in os.walk(d):
        for file in files:
            if file.endswith('.py'):
                filepath = os.path.join(root, file)
                try:
                    with open(filepath, 'r', encoding='utf-8') as f:
                        content = f.read()
                    
                    # Replace both daily_data and quant_signals with pikachuv2
                    new_content = re.sub(r'[\'"]daily_data[\'"]', "'pikachu_v2'", content)
                    new_content = re.sub(r'[\'"]quant_signals[\'"]', "'pikachu_v2'", new_content)
                    
                    if new_content != content:
                        with open(filepath, 'w', encoding='utf-8') as f:
                            f.write(new_content)
                        print(f"Updated: {filepath}")
                except Exception as e:
                    print(f"Error processing {filepath}: {e}")
