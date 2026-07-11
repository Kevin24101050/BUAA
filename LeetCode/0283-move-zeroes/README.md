# 283. 移动零

## 题目描述

给定一个数组 `nums`，将所有 `0` 移动到数组末尾，同时保持非零元素的相对顺序。要求在不复制数组的情况下原地修改数组。

## 解题思路

使用下标 `i` 从左向右检查数组，并用 `end` 表示尚未处理区域的右边界：

- 如果 `nums[i]` 不是 `0`，将 `i` 向右移动一位。
- 如果 `nums[i]` 是 `0`，使用 `pop(i)` 删除它，再向数组末尾添加一个 `0`。
- 删除元素后，后一个元素会移动到下标 `i`，所以此时不增加 `i`。
- 每移动一个 `0`，就将 `end` 减一，避免再次检查已经移到末尾的 `0`。

## Python 代码

```python
from typing import List


class Solution:
    def moveZeroes(self, nums: List[int]) -> None:
        i = 0
        end = len(nums)

        while i < end:
            if nums[i] == 0:
                nums.pop(i)
                nums.append(0)
                end -= 1
            else:
                i += 1
```

## 复杂度分析

- 时间复杂度：最坏为 `O(n²)`。因为 `pop(i)` 会使后面的元素整体向左移动。
- 空间复杂度：`O(1)`，直接在原数组上操作。

