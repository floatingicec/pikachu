import { Router, Response } from 'express';
import { body, validationResult } from 'express-validator';
import { User, Address } from '../models';
import { authenticate, AuthRequest } from '../middleware/auth';

const router = Router();

router.get('/profile', authenticate, async (req: AuthRequest, res: Response) => {
  try {
    const user = await User.findByPk(req.user?.id);
    if (!user) {
      res.status(404).json({ message: 'User not found' });
      return;
    }

    res.json({
      id: user.id,
      email: user.email,
      name: user.name,
      phone: user.phone,
      profileImage: user.profileImage,
      createdAt: user.createdAt,
    });
  } catch (error) {
    console.error('Get profile error:', error);
    res.status(500).json({ message: 'Internal server error' });
  }
});

router.patch(
  '/profile',
  authenticate,
  [
    body('name').optional().trim().notEmpty(),
    body('phone').optional().trim().notEmpty(),
    body('profileImage').optional().isURL(),
  ],
  async (req: AuthRequest, res: Response) => {
    try {
      const errors = validationResult(req);
      if (!errors.isEmpty()) {
        res.status(400).json({ errors: errors.array() });
        return;
      }

      const user = await User.findByPk(req.user?.id);
      if (!user) {
        res.status(404).json({ message: 'User not found' });
        return;
      }

      const { name, phone, profileImage } = req.body;

      if (name) user.name = name;
      if (phone) user.phone = phone;
      if (profileImage) user.profileImage = profileImage;

      await user.save();

      res.json({
        message: 'Profile updated successfully',
        user: {
          id: user.id,
          email: user.email,
          name: user.name,
          phone: user.phone,
          profileImage: user.profileImage,
        },
      });
    } catch (error) {
      console.error('Update profile error:', error);
      res.status(500).json({ message: 'Internal server error' });
    }
  }
);

router.get('/addresses', authenticate, async (req: AuthRequest, res: Response) => {
  try {
    const addresses = await Address.findAll({
      where: { userId: req.user?.id },
      order: [['isDefault', 'DESC'], ['createdAt', 'DESC']],
    });

    res.json({ addresses });
  } catch (error) {
    console.error('Get addresses error:', error);
    res.status(500).json({ message: 'Internal server error' });
  }
});

router.post(
  '/addresses',
  authenticate,
  [
    body('label').trim().notEmpty(),
    body('address').trim().notEmpty(),
    body('latitude').optional().isFloat(),
    body('longitude').optional().isFloat(),
    body('isDefault').optional().isBoolean(),
  ],
  async (req: AuthRequest, res: Response) => {
    try {
      const errors = validationResult(req);
      if (!errors.isEmpty()) {
        res.status(400).json({ errors: errors.array() });
        return;
      }

      const { label, address, latitude, longitude, isDefault } = req.body;

      if (isDefault) {
        await Address.update(
          { isDefault: false },
          { where: { userId: req.user?.id, isDefault: true } }
        );
      }

      const newAddress = await Address.create({
        userId: req.user?.id,
        label,
        address,
        latitude,
        longitude,
        isDefault: isDefault || false,
      });

      res.status(201).json({
        message: 'Address added successfully',
        address: newAddress,
      });
    } catch (error) {
      console.error('Add address error:', error);
      res.status(500).json({ message: 'Internal server error' });
    }
  }
);

router.delete('/addresses/:id', authenticate, async (req: AuthRequest, res: Response) => {
  try {
    const address = await Address.findOne({
      where: { id: req.params.id, userId: req.user?.id },
    });

    if (!address) {
      res.status(404).json({ message: 'Address not found' });
      return;
    }

    await address.destroy();

    res.json({ message: 'Address deleted successfully' });
  } catch (error) {
    console.error('Delete address error:', error);
    res.status(500).json({ message: 'Internal server error' });
  }
});

export default router;
